package owner

import (
	"context"
	"errors"
	"fmt"
	"io"
	"io/fs"
	"log/slog"
	"os"
	"path/filepath"
	"slices"
	"testing"
	"time"

	"google.golang.org/protobuf/proto"

	"github.com/openweir/app-desktop/src/core/internal/control"
	"github.com/openweir/app-desktop/src/core/internal/controlpb"
	"github.com/openweir/app-desktop/src/core/internal/engine"
	"github.com/openweir/app-desktop/src/core/internal/peer"
	"github.com/openweir/app-desktop/src/core/internal/sysproxy"
)

// machine stands in for Windows or Linux: who is signed in to which session, each user's
// proxy settings, the service restarts asked for, and who may not claim. The users, alice and
// bob, are of this system's kind (ids_*_test.go).
type machine struct {
	secured  map[string]string
	sessions map[uint32]string
	proxies  map[string]sysproxy.Settings
	restarts int
	logons   map[uint32]int64
	refused  map[string]error
	asked    func() // called as MayClaim answers
}

func newMachine() *machine {
	return &machine{secured: map[string]string{}, sessions: map[uint32]string{}, proxies: map[string]sysproxy.Settings{}}
}

func (m *machine) SecureDir(dir, reader string) error {
	m.secured[dir] = reader
	return os.MkdirAll(dir, 0o700)
}

func (m *machine) SessionUser(session uint32) (string, error) {
	if sid, ok := m.sessions[session]; ok {
		return sid, nil
	}
	return "", fmt.Errorf("no session %d", session)
}

func (m *machine) SessionLogonTime(session uint32) (int64, error) {
	if value, ok := m.logons[session]; ok {
		if value <= 0 {
			return 0, fmt.Errorf("unavailable logon time")
		}
		return value, nil
	}
	return int64(session) + 1000, nil
}

func (m *machine) SignedIn(sid string) []uint32 {
	var sessions []uint32
	for session, user := range m.sessions {
		if user == sid {
			sessions = append(sessions, session)
		}
	}
	slices.Sort(sessions)
	return sessions
}

func (m *machine) ReadProxy(session uint32) (sysproxy.Settings, error) {
	sid, err := m.SessionUser(session)
	return m.proxies[sid], err
}

func (m *machine) WriteProxy(session uint32, settings sysproxy.Settings) error {
	sid, err := m.SessionUser(session)
	if err == nil {
		m.proxies[sid] = settings
	}
	return err
}

func (m *machine) Restart() { m.restarts++ }

func (m *machine) NetworkReady() bool { return true }

func (m *machine) MayClaim(_ context.Context, caller peer.Identity) error {
	if m.asked != nil {
		m.asked()
	}
	return m.refused[caller.UserID]
}

// fakeCore is the dispatcher's side: Resume and Suspend report back as the dispatcher does.
type fakeCore struct {
	host    *Service
	running bool
	resumed []*controlpb.StartRequest
	stops   int // a take-over's stops
	stopErr error
	// resumeErr is what a resume fails with, as when the core cannot open its ports.
	resumeErr     error
	failedResumes int
}

func (c *fakeCore) Running() bool { return c.running }

// stop is what the dispatcher hands TakeOver: the engine's Stop, under the lock it holds.
func (c *fakeCore) stop() error {
	c.stops++
	if c.stopErr != nil {
		return c.stopErr
	}
	c.running = false
	return nil
}

func (c *fakeCore) Resume(start *controlpb.StartRequest) error {
	c.running = true
	c.resumed = append(c.resumed, start)
	return c.host.Applied(start, current)
}

func (c *fakeCore) Suspend() error {
	c.running = false
	return c.host.Suspended()
}

func (c *fakeCore) ResumeContext(ctx context.Context, start *controlpb.StartRequest) error {
	if err := ctx.Err(); err != nil {
		return err
	}
	if c.resumeErr != nil {
		c.failedResumes++
		return c.resumeErr
	}
	return c.Resume(start)
}

func (c *fakeCore) SuspendContext(ctx context.Context) error {
	if err := ctx.Err(); err != nil {
		return err
	}
	return c.Suspend()
}

// bundled is the GEO data an installer ships, in a directory of its own.
func bundled(t *testing.T) string {
	t.Helper()
	dir := t.TempDir()
	for name, content := range map[string]string{
		"GeoSite.dat": "bundled site", "GeoIP.dat": "bundled ip",
		"geoip.metadb": "bundled mmdb", "ASN.mmdb": "bundled asn",
	} {
		if err := os.WriteFile(filepath.Join(dir, name), []byte(content), 0o600); err != nil {
			t.Fatal(err)
		}
	}
	return dir
}

// start runs the service as a new process would: Open, then Attach, whose sign-in it waits
// for.
func start(t *testing.T, root string, m *machine) (*Service, *fakeCore, string) {
	t.Helper()
	service, home, err := Open(context.Background(), root, bundled(t), m, slog.New(slog.NewTextHandler(io.Discard, nil)))
	if err != nil {
		t.Fatal(err)
	}
	core := &fakeCore{host: service}
	service.Attach(core)
	settle(t, service)
	return service, core, home
}

// settle waits until the service has handled the sign-ins and sign-outs it was told of.
func settle(t *testing.T, s *Service) {
	t.Helper()
	eventually(t, func() bool { s.mu.Lock(); defer s.mu.Unlock(); return len(s.sessionJobs) == 0 })
}

// signIn and signOut report a sign-in or a sign-out as the SCM does, and wait for the service
// to handle it.
func signIn(t *testing.T, s *Service, session uint32) {
	t.Helper()
	s.SessionChanged(session, true)
	settle(t, s)
}

func signOut(t *testing.T, s *Service, session uint32) {
	t.Helper()
	s.SessionChanged(session, false)
	settle(t, s)
}

// geoData is what home holds of the GEO data, by file name.
func geoData(t *testing.T, home string) map[string]string {
	t.Helper()
	found := map[string]string{}
	for _, name := range []string{"GeoSite.dat", "GeoIP.dat", "geoip.metadb", "ASN.mmdb"} {
		content, err := os.ReadFile(filepath.Join(home, name))
		if err == nil {
			found[name] = string(content)
		} else if !errors.Is(err, fs.ErrNotExist) {
			t.Fatal(err)
		}
	}
	return found
}

// current and supersede stand in for the dispatcher's stop generation, which the tests
// here leave alone: every start is current, and a Stop supersedes nothing.
func current() bool { return true }

func supersede() {}

func as(sid string, session uint32) peer.Identity {
	return peer.Identity{UserID: sid, SessionID: session}
}

// elevated is sid with an administrator's rights, as the take-over helper runs.
func elevated(sid string, session uint32) peer.Identity {
	return peer.Identity{UserID: sid, SessionID: session, Administrator: true}
}

func profile(systemProxy bool) *controlpb.StartRequest {
	return &controlpb.StartRequest{
		Source:    &controlpb.StartRequest_ConfigYaml{ConfigYaml: "mixed-port: 9347\n"},
		Overrides: []string{"mode: rule\n"},
		Options:   &controlpb.RunOptions{SystemProxyEnabled: systemProxy, MixedPort: 9347, TunEnabled: true},
	}
}

func TestValidSID(t *testing.T) {
	for _, sid := range []string{"S-1-5-21-1004336348-1177238915-682003330-1001", "S-1-5-18", "S-1-5-32-544"} {
		if !ValidSID(sid) {
			t.Errorf("ValidSID(%q) = false", sid)
		}
	}
	for _, sid := range []string{"", "S-1-", "S-1-5-", "S-1-5--1", `S-1-5-21\..\x`, "S-1-5-21/1", "s-1-5-18", "S-1-5-18 ", "S-1-99999999999"} {
		if ValidSID(sid) {
			t.Errorf("ValidSID(%q) = true", sid)
		}
	}
}

func TestValidUID(t *testing.T) {
	for _, uid := range []string{"0", "1000", "65534", "4294967294"} {
		if !ValidUID(uid) {
			t.Errorf("ValidUID(%q) = false", uid)
		}
	}
	for _, uid := range []string{"", "-1", "+1", "01000", "00", "1000 ", " 1000", "1e3", "4294967295", "4294967296",
		"99999999999", "../0", "S-1-5-18", "１０００"} {
		if ValidUID(uid) {
			t.Errorf("ValidUID(%q) = true", uid)
		}
	}
}

// The platform decides who may become the owner from where they are (D66 on Linux); the owner
// claiming again is not asked, nor is anyone told no when the service restarts anyway.
func TestClaimNeedsThePlatformsLeave(t *testing.T) {
	root, m := t.TempDir(), newMachine()
	notHere := errors.New("not at this machine")
	m.refused = map[string]error{bob: notHere}
	service, _, _ := start(t, root, m)
	if err := service.Claim(context.Background(), as(bob, 2)); !errors.Is(err, notHere) || m.restarts != 0 {
		t.Fatalf("a refused claim = %v after %d restarts", err, m.restarts)
	}
	if err := service.TakeOver(context.Background(), elevated(bob, 2), func() error { t.Fatal("stopped"); return nil }); !errors.Is(err, notHere) {
		t.Fatalf("a refused take-over = %v", err)
	}
	if _, ok, _ := LoadRecord(root); ok {
		t.Fatal("recorded a refused owner")
	}
	if err := service.Claim(context.Background(), as(alice, 1)); !errors.Is(err, control.ErrRestarting) {
		t.Fatalf("claim = %v", err)
	}

	service, _, _ = start(t, root, m)
	m.refused[alice] = notHere
	if err := service.Claim(context.Background(), as(alice, 3)); err != nil {
		t.Fatalf("the owner's claim = %v", err)
	}
}

// A claim whose caller gave up while the platform was asked makes no one the owner: the
// dispatcher drops its late answer, so it must have changed nothing.
func TestAClaimPastItsDeadlineMakesNoOwner(t *testing.T) {
	root, m := t.TempDir(), newMachine()
	service, _, _ := start(t, root, m)
	ended, cancel := context.WithCancel(context.Background())
	cancel()
	if err := service.Claim(ended, as(alice, 1)); !errors.Is(err, context.Canceled) || m.restarts != 0 {
		t.Fatalf("a claim past its deadline = %v after %d restarts", err, m.restarts)
	}
	if err := service.TakeOver(ended, elevated(bob, 2), func() error { t.Fatal("stopped"); return nil }); !errors.Is(err, context.Canceled) {
		t.Fatalf("a take-over past its deadline = %v", err)
	}
	if _, ok, _ := LoadRecord(root); ok {
		t.Fatal("recorded an owner past the claim's deadline")
	}
}

// Nor one whose deadline passes while it waits its turn to record the owner.
func TestAClaimThatWaitedPastItsDeadlineMakesNoOwner(t *testing.T) {
	root, m := t.TempDir(), newMachine()
	service, _, _ := start(t, root, m)
	ctx, cancel := context.WithTimeout(context.Background(), 50*time.Millisecond)
	defer cancel()
	// Someone else holds the service from the platform's answer until past the deadline.
	m.asked = func() {
		service.mu.Lock()
		go func() {
			<-ctx.Done()
			service.mu.Unlock()
		}()
	}
	claimed := make(chan error, 1)
	go func() { claimed <- service.Claim(ctx, as(alice, 1)) }()
	if err := <-claimed; !errors.Is(err, context.DeadlineExceeded) || m.restarts != 0 {
		t.Fatalf("a claim that waited past its deadline = %v after %d restarts", err, m.restarts)
	}
	if _, ok, _ := LoadRecord(root); ok {
		t.Fatal("recorded an owner past the claim's deadline")
	}
}

// A process opens mihomo in one owner's home for its whole life (§3.2): the first claim,
// and any claim by someone else, records the new owner and restarts the service.
func TestClaimRestartsForANewOwner(t *testing.T) {
	root, m := t.TempDir(), newMachine()
	service, _, home := start(t, root, m)
	if home != "" || m.secured[root] != "" || m.secured[filepath.Join(root, usersDir)] != "" {
		t.Fatalf("home %q, secured %v", home, m.secured)
	}
	if users, err := os.ReadDir(filepath.Join(root, usersDir)); err != nil || len(users) != 0 {
		t.Fatalf("users = %v, %v", users, err)
	}
	if got := service.Ownership(as(alice, 1)); got != controlpb.Ownership_OWNERSHIP_AVAILABLE {
		t.Fatalf("ownership = %v", got)
	}
	if err := service.Admit(as(alice, 1)); !errors.Is(err, control.ErrNotClaimed) {
		t.Fatalf("admit before a claim: %v", err)
	}
	if err := service.Claim(context.Background(), as(alice, 1)); !errors.Is(err, control.ErrRestarting) || m.restarts != 1 {
		t.Fatalf("claim = %v after %d restarts", err, m.restarts)
	}
	if err := service.Admit(as(alice, 1)); !errors.Is(err, control.ErrRestarting) {
		t.Fatalf("admit while restarting: %v", err)
	}
	if err := service.Claim(context.Background(), as(alice, 1)); !errors.Is(err, control.ErrRestarting) || m.restarts != 1 {
		t.Fatalf("second claim = %v after %d restarts", err, m.restarts)
	}

	service, _, home = start(t, root, m)
	if home != Home(root, alice) || m.secured[home] != alice {
		t.Fatalf("home %q, secured %v", home, m.secured)
	}
	if got := geoData(t, home); len(got) != 4 || got["GeoSite.dat"] != "bundled site" || got["GeoIP.dat"] != "bundled ip" || got["geoip.metadb"] != "bundled mmdb" || got["ASN.mmdb"] != "bundled asn" {
		t.Fatalf("GEO data = %v", got)
	}
	if err := service.Admit(as(alice, 1)); err != nil {
		t.Fatal(err)
	}
	if got := service.Ownership(as(alice, 1)); got != controlpb.Ownership_OWNERSHIP_CALLER {
		t.Fatalf("owner's ownership = %v", got)
	}
	if got := service.Ownership(as(bob, 2)); got != controlpb.Ownership_OWNERSHIP_AVAILABLE {
		t.Fatalf("other user's ownership = %v", got)
	}
	if err := service.Admit(as(bob, 2)); !errors.Is(err, control.ErrNotClaimed) {
		t.Fatalf("admit another user: %v", err)
	}
	// The owner claiming from another session moves the session the service uses.
	if err := service.Claim(context.Background(), as(alice, 3)); err != nil || m.restarts != 1 {
		t.Fatalf("owner's claim = %v after %d restarts", err, m.restarts)
	}
	if record, _, _ := LoadRecord(root); record != (Record{SID: alice, Session: 3}) {
		t.Fatalf("record = %+v", record)
	}
	if err := service.Claim(context.Background(), as("not a user", 2)); err == nil {
		t.Fatal("claimed without a user ID")
	}
}

// The home keeps the GEO data the engine's updates wrote there (docs/routing.md §8.4), and
// a service without the bundled data still opens it: mihomo downloads what a rule needs.
func TestOpenSeedsWhatTheHomeLacks(t *testing.T) {
	root, m := t.TempDir(), newMachine()
	if err := SaveRecord(root, Record{SID: alice, Session: 1}); err != nil {
		t.Fatal(err)
	}
	home := Home(root, alice)
	if err := os.MkdirAll(home, 0o700); err != nil {
		t.Fatal(err)
	}
	for name, content := range map[string]string{
		"GeoIP.dat": "updated ip", "geoip.metadb": "updated mmdb", "ASN.mmdb": "updated asn",
	} {
		if err := os.WriteFile(filepath.Join(home, name), []byte(content), 0o600); err != nil {
			t.Fatal(err)
		}
	}
	if _, _, opened := start(t, root, m); opened != home {
		t.Fatalf("home = %q", opened)
	}
	if got := geoData(t, home); len(got) != 4 || got["GeoSite.dat"] != "bundled site" || got["GeoIP.dat"] != "updated ip" || got["geoip.metadb"] != "updated mmdb" || got["ASN.mmdb"] != "updated asn" {
		t.Fatalf("GEO data = %v", got)
	}

	root = t.TempDir()
	if err := SaveRecord(root, Record{SID: bob, Session: 2}); err != nil {
		t.Fatal(err)
	}
	_, opened, err := Open(context.Background(), root, filepath.Join(t.TempDir(), "missing"), m, slog.New(slog.NewTextHandler(io.Discard, nil)))
	if err != nil || opened != Home(root, bob) {
		t.Fatalf("home = %q, %v", opened, err)
	}
	if got := geoData(t, opened); len(got) != 0 {
		t.Fatalf("GEO data = %v", got)
	}
}

func TestOtherUserWaitsForTheTunnel(t *testing.T) {
	root, m := t.TempDir(), newMachine()
	if err := SaveRecord(root, Record{SID: alice, Session: 1}); err != nil {
		t.Fatal(err)
	}
	service, core, _ := start(t, root, m)
	core.running = true
	if got := service.Ownership(as(bob, 2)); got != controlpb.Ownership_OWNERSHIP_OTHER {
		t.Fatalf("ownership = %v", got)
	}
	if err := service.Admit(as(bob, 2)); !errors.Is(err, control.ErrOwnedByOtherUser) {
		t.Fatalf("admit = %v", err)
	}
	if err := service.Claim(context.Background(), as(bob, 2)); !errors.Is(err, control.ErrOwnedByOtherUser) || m.restarts != 0 {
		t.Fatalf("claim = %v after %d restarts", err, m.restarts)
	}
	core.running = false
	if err := service.Claim(context.Background(), as(bob, 2)); !errors.Is(err, control.ErrRestarting) || m.restarts != 1 {
		t.Fatalf("claim of a stopped tunnel = %v after %d restarts", err, m.restarts)
	}
	if _, _, home := start(t, root, m); home != Home(root, bob) {
		t.Fatalf("home = %q", home)
	}
}

// Service recovery preserves a connection only within the same Windows logon.
func TestTunnelRecoveryIsScopedToLogon(t *testing.T) {
	for _, tc := range []struct {
		name    string
		session uint32
		logon   int64
		recover bool
	}{
		{"service restart", 1, 1001, true},
		{"new session", 4, 1004, false},
		{"reused session after reboot", 1, 2001, false},
		{"cannot query logon", 1, 0, false},
	} {
		t.Run(tc.name, func(t *testing.T) {
			root, m := t.TempDir(), newMachine()
			m.sessions[1] = alice
			if err := SaveRecord(root, Record{SID: alice, Session: 1}); err != nil {
				t.Fatal(err)
			}
			service, core, home := start(t, root, m)
			core.running = true
			if err := service.Applied(profile(false), current); err != nil {
				t.Fatal(err)
			}
			if !(kept{home}).wasRunning() {
				t.Fatal("connection intent was not kept")
			}
			// No Close or sign-out: model a crash or an abrupt power loss.
			m.sessions = map[uint32]string{tc.session: alice}
			m.logons = map[uint32]int64{tc.session: tc.logon}
			service, core, _ = start(t, root, m)
			if core.running != tc.recover || service.ResumeAllowed() != tc.recover {
				t.Fatalf("running=%v allowed=%v, want %v", core.running, service.ResumeAllowed(), tc.recover)
			}
			if tc.recover && (len(core.resumed) != 1 || !proto.Equal(core.resumed[0], profile(false))) {
				t.Fatalf("resumed %v", core.resumed)
			}
			if !tc.recover && (len(core.resumed) != 0 || (kept{home}).wasRunning()) {
				t.Fatal("previous logon's connection survived")
			}
		})
	}
}

func TestNewLoginWaitsForExplicitConnection(t *testing.T) {
	root, m := t.TempDir(), newMachine()
	m.sessions[1] = alice
	if err := SaveRecord(root, Record{SID: alice, Session: 1}); err != nil {
		t.Fatal(err)
	}
	service, core, home := start(t, root, m)
	core.running = true
	if err := service.Applied(profile(false), current); err != nil {
		t.Fatal(err)
	}
	// The service starts before anyone has signed in.
	m.sessions = map[uint32]string{}
	service, core, _ = start(t, root, m)
	m.sessions[2] = bob
	signIn(t, service, 2)
	if len(core.resumed) != 0 {
		t.Fatal("resumed for another user")
	}
	m.sessions[4] = alice
	// A power event before SessionLogon finishes cannot bypass logon verification.
	if service.ResumeAllowed() {
		t.Fatal("recovery allowed before logon verification")
	}
	signIn(t, service, 4)
	if len(core.resumed) != 0 || (kept{home}).wasRunning() {
		t.Fatal("resumed at a new login")
	}
	core.running = true // explicit UI start, including an enabled login task
	if err := service.Applied(profile(false), current); err != nil {
		t.Fatal(err)
	}
	service, core, _ = start(t, root, m)
	if !core.running {
		t.Fatal("explicit start did not allow same-logon recovery")
	}
	signOut(t, service, 2)
	if !core.running {
		t.Fatal("stopped for another user's logoff")
	}
	delete(m.sessions, 4)
	signOut(t, service, 4)
	if core.running || (kept{home}).wasRunning() {
		t.Fatal("owner logoff retained connection intent")
	}
	m.sessions[5] = alice
	signIn(t, service, 5)
	if core.running {
		t.Fatal("resumed after logoff")
	}
}

func TestLegacyOwnerDoesNotRecoverAcrossLogin(t *testing.T) {
	root, m := t.TempDir(), newMachine()
	m.sessions[1] = alice
	if err := SaveRecord(root, Record{SID: alice, Session: 1}); err != nil {
		t.Fatal(err)
	}
	service, core, _ := start(t, root, m)
	core.running = true
	if err := service.Applied(profile(false), current); err != nil {
		t.Fatal(err)
	}
	// Old versions kept no logon timestamp. Fail closed until the UI connects.
	if err := SaveRecord(root, Record{SID: alice, Session: 1}); err != nil {
		t.Fatal(err)
	}
	service, core, _ = start(t, root, m)
	if core.running || service.ResumeAllowed() {
		t.Fatal("legacy state silently resumed")
	}
}

func TestStopIntentIsKeptBeforeTheCoreCanStop(t *testing.T) {
	root, m := t.TempDir(), newMachine()
	m.sessions[1], m.sessions[2] = alice, bob
	if err := SaveRecord(root, Record{SID: alice, Session: 1}); err != nil {
		t.Fatal(err)
	}
	service, core, home := start(t, root, m)
	core.running = true
	if err := service.Applied(profile(false), current); err != nil {
		t.Fatal(err)
	}
	if err := service.StopRequested(as(bob, 2), supersede); !errors.Is(err, control.ErrOwnedByOtherUser) {
		t.Fatalf("other user stopped the owner: %v", err)
	}
	if !service.ResumeAllowed() {
		t.Fatal("the other user's refusal changed the owner's intent")
	}
	if err := service.StopRequested(as(alice, 1), supersede); err != nil {
		t.Fatal(err)
	}
	if !core.running || (kept{home}).wasRunning() || service.ResumeAllowed() {
		t.Fatal("stop intent was not kept independently of core cleanup")
	}
	// The core may be stuck, so recovery replaces the process instead of stopping it.
	_, restarted, _ := start(t, root, m)
	if restarted.running || len(restarted.resumed) != 0 {
		t.Fatal("service recovery undid the user's disconnect")
	}
}

func TestSystemProxyIsTheOwners(t *testing.T) {
	root, m := t.TempDir(), newMachine()
	if err := SaveRecord(root, Record{SID: alice, Session: 1}); err != nil {
		t.Fatal(err)
	}
	theirs := sysproxy.Settings{Flags: sysproxy.Direct | sysproxy.AutoDetect, AutoConfigURL: "http://wpad/wpad.dat"}
	m.sessions[1], m.proxies[alice] = alice, theirs
	m.sessions[2], m.proxies[bob] = bob, sysproxy.Settings{Flags: sysproxy.Direct}
	service, core, home := start(t, root, m)

	if err := service.SetSystemProxy(true); !errors.Is(err, engine.ErrNotRunning) {
		t.Fatalf("set while stopped: %v", err)
	}
	core.running = true
	if err := service.Applied(profile(true), current); err != nil {
		t.Fatal(err)
	}
	if m.proxies[alice] != sysproxy.Core(9347) || !service.SystemProxyEnabled() {
		t.Fatalf("alice's proxy = %+v", m.proxies[alice])
	}
	if m.proxies[bob] != (sysproxy.Settings{Flags: sysproxy.Direct}) {
		t.Fatalf("bob's proxy = %+v", m.proxies[bob])
	}
	if err := service.SetSystemProxy(false); err != nil {
		t.Fatal(err)
	}
	if m.proxies[alice] != theirs || service.SystemProxyEnabled() {
		t.Fatalf("alice's proxy = %+v after turning it off", m.proxies[alice])
	}
	if saved, _ := (kept{home}).profile(); saved.GetOptions().GetSystemProxyEnabled() || !(kept{home}).wasRunning() {
		t.Fatalf("kept %v", saved)
	}
	if err := service.SetSystemProxy(true); err != nil {
		t.Fatal(err)
	}

	// Signing out leaves the service unable to write the owner's settings; their next
	// sign-in restores those settings before a new explicit connection.
	delete(m.sessions, 1)
	signOut(t, service, 1)
	if _, saved, _ := (kept{home}).previousProxy(); !saved || service.SystemProxyEnabled() {
		t.Fatalf("saved %v, enabled %v after sign-out", saved, service.SystemProxyEnabled())
	}
	m.sessions[3] = alice
	signIn(t, service, 3)
	if core.running || m.proxies[alice] != theirs {
		t.Fatalf("running %v, proxy %+v before explicit connection", core.running, m.proxies[alice])
	}
	core.running = true
	if err := service.Applied(profile(true), current); err != nil {
		t.Fatal(err)
	}
	if !core.running || m.proxies[alice] != sysproxy.Core(9347) {
		t.Fatalf("running %v, proxy %+v after sign-in", core.running, m.proxies[alice])
	}
	// The service stopping gives them back too, and its next start takes them again.
	service.Close()
	if m.proxies[alice] != theirs || !(kept{home}).wasRunning() {
		t.Fatalf("proxy %+v after the service stopped", m.proxies[alice])
	}
	service, core, _ = start(t, root, m)
	if !core.running || m.proxies[alice] != sysproxy.Core(9347) {
		t.Fatalf("running %v, proxy %+v after the service started", core.running, m.proxies[alice])
	}
	core.running = false
	if err := service.Stopped(); err != nil {
		t.Fatal(err)
	}
	if _, saved, _ := (kept{home}).previousProxy(); saved || m.proxies[alice] != theirs {
		t.Fatalf("saved %v, proxy %+v after Stop", saved, m.proxies[alice])
	}
}

// The system proxy an earlier version pointed at its old port (7890 before 9347, D53) is the
// service's own, not the owner's: the next connect points it at the port in use, and turning
// it off gives the owner no proxy rather than one to a port nothing opens. So for settings
// an earlier version kept as the owner's.
func TestAStaleSystemProxyOfOursIsReplaced(t *testing.T) {
	root, m := t.TempDir(), newMachine()
	if err := SaveRecord(root, Record{SID: alice, Session: 1}); err != nil {
		t.Fatal(err)
	}
	m.sessions[1], m.proxies[alice] = alice, sysproxy.Core(7890)
	service, core, home := start(t, root, m)
	core.running = true
	if err := service.Applied(profile(true), current); err != nil {
		t.Fatal(err)
	}
	if m.proxies[alice] != sysproxy.Core(9347) {
		t.Fatalf("alice's proxy = %+v after connecting", m.proxies[alice])
	}
	unset := sysproxy.Settings{Flags: sysproxy.Direct}
	if previous, saved, _ := (kept{home}).previousProxy(); !saved || previous != unset {
		t.Fatalf("kept %+v (%v) as alice's own", previous, saved)
	}
	if err := service.SetSystemProxy(false); err != nil {
		t.Fatal(err)
	}
	if m.proxies[alice] != unset {
		t.Fatalf("alice's proxy = %+v after turning it off", m.proxies[alice])
	}

	if err := (kept{home}).savePreviousProxy(sysproxy.Core(7890)); err != nil {
		t.Fatal(err)
	}
	if err := service.SetSystemProxy(true); err != nil {
		t.Fatal(err)
	}
	if err := service.SetSystemProxy(false); err != nil {
		t.Fatal(err)
	}
	if m.proxies[alice] != unset {
		t.Fatalf("alice's proxy = %+v restored from what an earlier version kept", m.proxies[alice])
	}
	for _, settings := range []sysproxy.Settings{
		{Flags: sysproxy.Direct | sysproxy.Proxy, Server: "127.0.0.1:7890"}, // a Clash client's
		{Flags: sysproxy.Direct | sysproxy.Proxy, Server: "proxy.example:7890", Bypass: sysproxy.Bypass},
	} {
		if sysproxy.Ours(settings) {
			t.Errorf("%+v taken for the service's own", settings)
		}
	}
}

// A former owner whose settings could not be restored before someone else claimed the
// service gets them back at their next sign-in.
func TestFormerOwnerGetsTheirProxyBack(t *testing.T) {
	root, m := t.TempDir(), newMachine()
	if err := SaveRecord(root, Record{SID: alice, Session: 1}); err != nil {
		t.Fatal(err)
	}
	theirs := sysproxy.Settings{Flags: sysproxy.Direct}
	m.sessions[1], m.proxies[alice] = alice, theirs
	service, core, _ := start(t, root, m)
	core.running = true
	if err := service.Applied(profile(true), current); err != nil {
		t.Fatal(err)
	}
	delete(m.sessions, 1)
	signOut(t, service, 1)
	m.sessions[2] = bob
	if err := service.Claim(context.Background(), as(bob, 2)); !errors.Is(err, control.ErrRestarting) {
		t.Fatal(err)
	}
	service, _, _ = start(t, root, m)
	m.sessions[3] = alice
	signIn(t, service, 3)
	if m.proxies[alice] != theirs {
		t.Fatalf("alice's proxy = %+v", m.proxies[alice])
	}
	if _, saved, _ := (kept{Home(root, alice)}).previousProxy(); saved {
		t.Fatal("alice's settings are still kept")
	}
}

// A tunnel that does not come back after a crash takes the system proxy the crashed process
// left with it, which points at a port nothing listens on: the owner gets theirs back.
func TestFailedResumeGivesTheProxyBack(t *testing.T) {
	root, m := t.TempDir(), newMachine()
	if err := SaveRecord(root, Record{SID: alice, Session: 1}); err != nil {
		t.Fatal(err)
	}
	theirs := sysproxy.Settings{Flags: sysproxy.Direct}
	m.sessions[1], m.proxies[alice] = alice, theirs
	service, core, home := start(t, root, m)
	core.running = true
	if err := service.Applied(profile(true), current); err != nil {
		t.Fatal(err)
	}
	// A crash: no Close. The next process's core cannot open the mixed port.
	service, _, err := Open(context.Background(), root, bundled(t), m, slog.New(slog.NewTextHandler(io.Discard, nil)))
	if err != nil {
		t.Fatal(err)
	}
	core = &fakeCore{host: service, resumeErr: errors.New("apply_failed: listen tcp 127.0.0.1:7890: address already in use")}
	service.Attach(core)
	settle(t, service)
	if core.failedResumes != 1 || core.running {
		t.Fatalf("%d failed resumes, running %v", core.failedResumes, core.running)
	}
	if m.proxies[alice] != theirs || service.SystemProxyEnabled() {
		t.Fatalf("alice's proxy = %+v", m.proxies[alice])
	}
	if _, saved, _ := (kept{home}).previousProxy(); saved {
		t.Fatal("alice's settings are still kept")
	}
}

// A claim by someone else names them the owner before the process exits for them. As it
// exits, the settings it kept in the former owner's home still go back to her, at once if she
// is signed in, or else at her next sign-in; the claimant's own settings stay as they are.
func TestClaimRestartGivesTheProxyToTheFormerOwner(t *testing.T) {
	for _, signedIn := range []bool{false, true} {
		t.Run(fmt.Sprintf("signed in %v", signedIn), func(t *testing.T) {
			root, m := t.TempDir(), newMachine()
			if err := SaveRecord(root, Record{SID: alice, Session: 1}); err != nil {
				t.Fatal(err)
			}
			theirs := sysproxy.Settings{Flags: sysproxy.Direct | sysproxy.AutoProxyURL, AutoConfigURL: "http://corp/pac"}
			bobs := sysproxy.Settings{Flags: sysproxy.Direct}
			m.sessions[1], m.proxies[alice] = alice, theirs
			service, core, home := start(t, root, m)
			core.running = true
			if err := service.Applied(profile(true), current); err != nil {
				t.Fatal(err)
			}
			// Her sign-out stops the tunnel, but the service cannot write her settings then.
			delete(m.sessions, 1)
			signOut(t, service, 1)
			m.sessions[2], m.proxies[bob] = bob, bobs
			if err := service.Claim(context.Background(), as(bob, 2)); !errors.Is(err, control.ErrRestarting) {
				t.Fatalf("claim = %v", err)
			}
			if signedIn {
				m.sessions[3] = alice // before the service heard of it
			}
			service.Close()
			if m.proxies[bob] != bobs {
				t.Fatalf("bob's proxy = %+v", m.proxies[bob])
			}
			if _, saved, _ := (kept{Home(root, bob)}).previousProxy(); saved {
				t.Fatal("alice's settings were kept as bob's")
			}
			_, saved, _ := (kept{home}).previousProxy()
			if signedIn && (saved || m.proxies[alice] != theirs) {
				t.Fatalf("saved %v, alice's proxy %+v as the service stopped", saved, m.proxies[alice])
			}
			if !signedIn && (!saved || m.proxies[alice] != sysproxy.Core(9347)) {
				t.Fatalf("saved %v, alice's proxy %+v while she is away", saved, m.proxies[alice])
			}
			if record, _, _ := LoadRecord(root); record != (Record{SID: bob, Session: 2}) {
				t.Fatalf("record = %+v", record)
			}

			service, _, _ = start(t, root, m)
			m.sessions[4] = alice
			signIn(t, service, 4)
			if m.proxies[alice] != theirs || m.proxies[bob] != bobs {
				t.Fatalf("alice's proxy %+v, bob's %+v", m.proxies[alice], m.proxies[bob])
			}
			if _, saved, _ := (kept{home}).previousProxy(); saved {
				t.Fatal("alice's settings are still kept")
			}
		})
	}
}

// An administrator takes over another user's running tunnel (decision D5b): it stops as
// after Stop, its owner gets their proxy settings back, and the service restarts for the
// administrator. Anyone else still waits.
func TestAdministratorTakesOver(t *testing.T) {
	root, m := t.TempDir(), newMachine()
	if err := SaveRecord(root, Record{SID: alice, Session: 1}); err != nil {
		t.Fatal(err)
	}
	theirs := sysproxy.Settings{Flags: sysproxy.Direct}
	m.sessions[1], m.proxies[alice] = alice, theirs
	m.sessions[2] = bob
	service, core, home := start(t, root, m)
	core.running = true
	if err := service.Applied(profile(true), current); err != nil {
		t.Fatal(err)
	}

	if err := service.TakeOver(context.Background(), as(bob, 2), core.stop); !errors.Is(err, control.ErrOwnedByOtherUser) {
		t.Fatalf("a take-over without an administrator's rights: %v", err)
	}
	if core.stops != 0 || !core.running || m.restarts != 0 || m.proxies[alice] != sysproxy.Core(9347) {
		t.Fatalf("%d stops, running %v, %d restarts", core.stops, core.running, m.restarts)
	}
	core.stopErr = errors.New("stuck")
	if err := service.TakeOver(context.Background(), elevated(bob, 2), core.stop); err == nil || errors.Is(err, control.ErrRestarting) {
		t.Fatalf("a take-over that could not stop the tunnel: %v", err)
	}
	if record, _, _ := LoadRecord(root); record.SID != alice || m.restarts != 0 {
		t.Fatalf("record %+v after %d restarts", record, m.restarts)
	}
	core.stopErr = nil
	if err := service.TakeOver(context.Background(), elevated(bob, 2), core.stop); !errors.Is(err, control.ErrRestarting) {
		t.Fatalf("take-over = %v", err)
	}
	if core.stops != 2 || core.running || m.restarts != 1 {
		t.Fatalf("%d stops, running %v, %d restarts", core.stops, core.running, m.restarts)
	}
	if m.proxies[alice] != theirs || (kept{home}).wasRunning() {
		t.Fatalf("alice's proxy %+v, was_running %v", m.proxies[alice], (kept{home}).wasRunning())
	}
	if _, saved, _ := (kept{home}).previousProxy(); saved {
		t.Fatal("alice's settings are still kept")
	}
	if record, _, _ := LoadRecord(root); record != (Record{SID: bob, Session: 2}) {
		t.Fatalf("record = %+v", record)
	}
	if err := service.Admit(as(alice, 1)); !errors.Is(err, control.ErrRestarting) {
		t.Fatalf("admit the former owner while restarting: %v", err)
	}

	// The new process serves bob; alice's UI sees his tunnel the usual way, and hers does
	// not come back when she signs in again.
	service, core, home = start(t, root, m)
	if home != Home(root, bob) {
		t.Fatalf("home = %q", home)
	}
	if err := service.Admit(as(bob, 2)); err != nil {
		t.Fatal(err)
	}
	core.running = true
	if err := service.Admit(as(alice, 1)); !errors.Is(err, control.ErrOwnedByOtherUser) {
		t.Fatalf("admit the former owner: %v", err)
	}
	m.sessions[3] = alice
	signIn(t, service, 3)
	if len(core.resumed) != 0 {
		t.Fatalf("resumed %v", core.resumed)
	}
	// With nothing to take over, a take-over is a claim: of a stopped tunnel, or of one's own.
	if err := service.TakeOver(context.Background(), elevated(bob, 4), core.stop); err != nil || core.stops != 0 {
		t.Fatalf("the owner's take-over = %v after %d stops", err, core.stops)
	}
	core.running = false
	if err := service.TakeOver(context.Background(), elevated(alice, 3), core.stop); !errors.Is(err, control.ErrRestarting) || core.stops != 0 {
		t.Fatalf("a take-over of a stopped tunnel = %v after %d stops", err, core.stops)
	}
}

// A former owner who is not signed in when an administrator takes over gets their proxy
// settings back at their next sign-in, as after signing out (D5).
func TestTakeOverKeepsTheProxyForTheNextSignIn(t *testing.T) {
	root, m := t.TempDir(), newMachine()
	if err := SaveRecord(root, Record{SID: alice, Session: 1}); err != nil {
		t.Fatal(err)
	}
	theirs := sysproxy.Settings{Flags: sysproxy.Direct | sysproxy.AutoDetect}
	m.sessions[1], m.proxies[alice] = alice, theirs
	service, core, home := start(t, root, m)
	core.running = true
	if err := service.Applied(profile(true), current); err != nil {
		t.Fatal(err)
	}
	// Her session went away without a sign-out the service heard of.
	delete(m.sessions, 1)
	m.sessions[2] = bob
	if err := service.TakeOver(context.Background(), elevated(bob, 2), core.stop); !errors.Is(err, control.ErrRestarting) {
		t.Fatalf("take-over = %v", err)
	}
	if _, saved, _ := (kept{home}).previousProxy(); !saved || m.proxies[alice] != sysproxy.Core(9347) {
		t.Fatalf("saved %v, alice's proxy %+v", saved, m.proxies[alice])
	}
	service, _, _ = start(t, root, m)
	m.sessions[3] = alice
	signIn(t, service, 3)
	if m.proxies[alice] != theirs {
		t.Fatalf("alice's proxy = %+v", m.proxies[alice])
	}
	if _, saved, _ := (kept{home}).previousProxy(); saved {
		t.Fatal("alice's settings are still kept")
	}
}
