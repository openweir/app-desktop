//go:build windows

package peer

import (
	"errors"
	"fmt"
	"net"
	"path/filepath"
	"slices"
	"sync"
	"unsafe"

	"golang.org/x/sys/windows"
)

type handleConn interface{ Fd() uintptr }

// PipeClientVerifier accepts only installedUI, the OpenWeir.exe beside the service, run in a
// user's session (docs/architecture.md §5.3), and returns that user's SID and session. It
// also accepts helper, the service's own executable, when an administrator runs it elevated
// to take over another user's tunnel (decision D5b, §5.4); run without those rights it is
// turned away. The connection it hands back holds the client's process and executable open
// until it closes: the process ID cannot pass to another process meanwhile, nor can the
// file be replaced. With a signer, as in signed release builds, the client's Authenticode
// signature must be one Windows trusts, by that signer.
func PipeClientVerifier(installedUI, helper string, signer Signer) Verifier {
	return func(conn net.Conn) (net.Conn, Identity, error) {
		pipe, ok := conn.(handleConn)
		if !ok {
			return nil, Identity{}, errors.New("control connection is not a named pipe")
		}
		var processID uint32
		if err := windows.GetNamedPipeClientProcessId(windows.Handle(pipe.Fd()), &processID); err != nil {
			return nil, Identity{}, fmt.Errorf("identify pipe client: %w", err)
		}
		held := &heldHandles{}
		identity, err := verify(processID, installedUI, helper, signer, held)
		if err != nil {
			held.close()
			return nil, Identity{}, err
		}
		return &verifiedConn{Conn: conn, held: held}, identity, nil
	}
}

func verify(processID uint32, installedUI, helper string, signer Signer, held *heldHandles) (Identity, error) {
	process, err := windows.OpenProcess(windows.PROCESS_QUERY_LIMITED_INFORMATION|windows.SYNCHRONIZE, false, processID)
	if err != nil {
		return Identity{}, fmt.Errorf("open pipe client process: %w", err)
	}
	held.add(process)
	imagePath, err := processImage(process)
	if err != nil {
		return Identity{}, err
	}
	image, err := openUnredirected(imagePath)
	if err != nil {
		return Identity{}, fmt.Errorf("open pipe client executable: %w", err)
	}
	held.add(image)
	isUI, err := isImage(image, installedUI)
	if err != nil {
		return Identity{}, fmt.Errorf("open the installed UI: %w", err)
	}
	isHelper := false
	if !isUI && helper != "" {
		if isHelper, err = isImage(image, helper); err != nil {
			return Identity{}, fmt.Errorf("open the service's executable: %w", err)
		}
	}
	if !isUI && !isHelper {
		return Identity{}, fmt.Errorf("pipe client %s is not the installed UI", imagePath)
	}
	if signer != (Signer{}) {
		name, certificate, err := TrustedSigner(imagePath, image)
		if err != nil {
			return Identity{}, fmt.Errorf("pipe client signature: %w", err)
		}
		if err := signer.check(name, certificate); err != nil {
			return Identity{}, fmt.Errorf("pipe client is %w", err)
		}
	}
	var sessionID uint32
	if err := windows.ProcessIdToSessionId(processID, &sessionID); err != nil {
		return Identity{}, fmt.Errorf("read pipe client session: %w", err)
	}
	if sessionID == 0 {
		return Identity{}, errors.New("pipe client is not in a user's session")
	}
	var token windows.Token
	if err := windows.OpenProcessToken(process, windows.TOKEN_QUERY, &token); err != nil {
		return Identity{}, fmt.Errorf("open pipe client token: %w", err)
	}
	defer token.Close()
	user, err := token.GetTokenUser()
	if err != nil {
		return Identity{}, fmt.Errorf("read pipe client user: %w", err)
	}
	admin, err := administrator(token)
	if err != nil {
		return Identity{}, fmt.Errorf("read pipe client groups: %w", err)
	}
	if isHelper && !admin {
		return Identity{}, errors.New("pipe client runs the service's executable without an administrator's rights")
	}
	// Had the process exited before its handle was open, the ID could be another's by now.
	if event, err := windows.WaitForSingleObject(process, 0); err != nil || event != uint32(windows.WAIT_TIMEOUT) {
		return Identity{}, errors.New("pipe client exited while it was checked")
	}
	return Identity{UserID: user.User.Sid.String(), SessionID: sessionID, Administrator: admin}, nil
}

// administrator says token has the Administrators group enabled. UAC filters an
// administrator's token down to one where the group only denies access, so their processes
// get it once the user confirmed an elevation; nothing short of that prompt gives it to a
// process that runs without it (decision D5b). With UAC off, an administrator's processes
// always have it.
func administrator(token windows.Token) (bool, error) {
	groups, err := token.GetTokenGroups()
	if err != nil {
		return false, err
	}
	for _, group := range groups.AllGroups() {
		if group.Sid.IsWellKnown(windows.WinBuiltinAdministratorsSid) {
			return group.Attributes&windows.SE_GROUP_ENABLED != 0 &&
				group.Attributes&windows.SE_GROUP_USE_FOR_DENY_ONLY == 0, nil
		}
	}
	return false, nil
}

func processImage(process windows.Handle) (string, error) {
	buffer := make([]uint16, windows.MAX_LONG_PATH)
	size := uint32(len(buffer))
	if err := windows.QueryFullProcessImageName(process, 0, &buffer[0], &size); err != nil {
		return "", fmt.Errorf("read pipe client executable: %w", err)
	}
	return windows.UTF16ToString(buffer[:size]), nil
}

// openLocked opens the file at path for reading and keeps it from being written, renamed or
// deleted while the handle is open. Only files on this computer's drives: one on a share
// would sign in to whoever serves it with the machine's account and wait for them. The open
// does not wait for a program holding an oplock on the file to let go of it; reading the
// file does.
func openLocked(path string) (windows.Handle, error) {
	return open(path, false)
}

// openUnredirected is openLocked for the executable a client runs, which the verifier opens
// as SYSTEM before it knows what it is: it follows no link on the way, so that no one can
// send it from a folder of theirs to a share. Windows names a process's executable by where
// the links led when it started, so a link on the way now was put in since.
func openUnredirected(path string) (windows.Handle, error) {
	return open(path, true)
}

func open(path string, direct bool) (windows.Handle, error) {
	if !onLocalDrive(path) {
		return 0, fmt.Errorf("%s is not on a drive of this computer", path)
	}
	full, flags := `\??\`+path, uint32(windows.OBJ_CASE_INSENSITIVE)
	if direct {
		device, err := deviceOf(filepath.VolumeName(path))
		if err != nil {
			return 0, err
		}
		full, flags = device+path[2:], flags|windows.OBJ_DONT_REPARSE
	}
	name, err := windows.NewNTUnicodeString(full)
	if err != nil {
		return 0, err
	}
	attributes := windows.OBJECT_ATTRIBUTES{ObjectName: name, Attributes: flags}
	attributes.Length = uint32(unsafe.Sizeof(attributes))
	var handle windows.Handle
	var status windows.IO_STATUS_BLOCK
	err = windows.NtCreateFile(&handle, windows.FILE_GENERIC_READ, &attributes, &status, nil,
		windows.FILE_ATTRIBUTE_NORMAL, windows.FILE_SHARE_READ, windows.FILE_OPEN,
		windows.FILE_NON_DIRECTORY_FILE|windows.FILE_SYNCHRONOUS_IO_NONALERT|windows.FILE_COMPLETE_IF_OPLOCKED, 0, 0)
	if err != nil && !errors.Is(err, windows.STATUS_OPLOCK_BREAK_IN_PROGRESS) {
		return 0, err
	}
	return handle, nil
}

// deviceOf is the device a drive letter such as "C:" names for this process.
func deviceOf(volume string) (string, error) {
	name, err := windows.UTF16PtrFromString(volume)
	if err != nil {
		return "", err
	}
	buffer := make([]uint16, windows.MAX_PATH)
	n, err := windows.QueryDosDevice(name, &buffer[0], uint32(len(buffer)))
	if err != nil {
		return "", fmt.Errorf("find the device of %s: %w", volume, err)
	}
	return windows.UTF16ToString(buffer[:n]), nil
}

// onLocalDrive says path is on a fixed or removable drive of this computer, by its letter.
func onLocalDrive(path string) bool {
	volume := filepath.VolumeName(path)
	if len(volume) != 2 || volume[1] != ':' {
		return false // a share, or a device path
	}
	root, err := windows.UTF16PtrFromString(volume + `\`)
	if err != nil {
		return false
	}
	switch windows.GetDriveType(root) {
	case windows.DRIVE_FIXED, windows.DRIVE_REMOVABLE, windows.DRIVE_RAMDISK:
		return true
	}
	return false
}

// isImage says the executable open as image is the file at path.
func isImage(image windows.Handle, path string) (bool, error) {
	file, err := openLocked(path)
	if err != nil {
		return false, err
	}
	defer windows.CloseHandle(file)
	return sameFile(image, file)
}

// sameFile compares volume and file IDs, which no path trick can fake.
func sameFile(a, b windows.Handle) (bool, error) {
	var first, second windows.ByHandleFileInformation
	if err := windows.GetFileInformationByHandle(a, &first); err != nil {
		return false, err
	}
	if err := windows.GetFileInformationByHandle(b, &second); err != nil {
		return false, err
	}
	return first.VolumeSerialNumber == second.VolumeSerialNumber &&
		first.FileIndexHigh == second.FileIndexHigh && first.FileIndexLow == second.FileIndexLow, nil
}

type heldHandles struct {
	once    sync.Once
	handles []windows.Handle
}

func (h *heldHandles) add(handle windows.Handle) { h.handles = append(h.handles, handle) }

func (h *heldHandles) close() {
	h.once.Do(func() {
		for _, handle := range h.handles {
			windows.CloseHandle(handle)
		}
	})
}

// verifiedConn lets go of the client's process and executable when it closes.
type verifiedConn struct {
	net.Conn
	held *heldHandles
}

func (c *verifiedConn) Close() error {
	err := c.Conn.Close()
	c.held.close()
	return err
}

var (
	wintrust                      = windows.NewLazySystemDLL("wintrust.dll")
	providerDataFromStateData     = wintrust.NewProc("WTHelperProvDataFromStateData")
	providerSignerFromChain       = wintrust.NewProc("WTHelperGetProvSignerFromChain")
	providerCertificateFromSigner = wintrust.NewProc("WTHelperGetProvCertFromChain")
)

// providerCertificate begins CRYPT_PROVIDER_CERT.
type providerCertificate struct {
	size        uint32
	certificate *windows.CertContext
}

// TrustedSigner is the certificate that signed file at path, its display name and DER
// encoding, when Windows trusts the signature; src/openweir/update/signature.py reads
// installers the same way. Revocation is not checked: that may need the network, and runs
// on every connection.
func TrustedSigner(path string, file windows.Handle) (string, []byte, error) {
	name, err := windows.UTF16PtrFromString(path)
	if err != nil {
		return "", nil, err
	}
	fileInfo := windows.WinTrustFileInfo{
		Size:     uint32(unsafe.Sizeof(windows.WinTrustFileInfo{})),
		FilePath: name,
		File:     file,
	}
	data := windows.WinTrustData{
		Size:                            uint32(unsafe.Sizeof(windows.WinTrustData{})),
		UIChoice:                        windows.WTD_UI_NONE,
		RevocationChecks:                windows.WTD_REVOKE_NONE,
		UnionChoice:                     windows.WTD_CHOICE_FILE,
		StateAction:                     windows.WTD_STATEACTION_VERIFY,
		FileOrCatalogOrBlobOrSgnrOrCert: unsafe.Pointer(&fileInfo),
		ProvFlags:                       windows.WTD_CACHE_ONLY_URL_RETRIEVAL | windows.WTD_REVOCATION_CHECK_NONE,
		UIContext:                       windows.WTD_UICONTEXT_EXECUTE,
	}
	action := windows.WINTRUST_ACTION_GENERIC_VERIFY_V2
	verifyErr := windows.WinVerifyTrustEx(windows.InvalidHWND, &action, &data)
	defer func() {
		data.StateAction = windows.WTD_STATEACTION_CLOSE
		windows.WinVerifyTrustEx(windows.InvalidHWND, &action, &data)
	}()
	if verifyErr != nil {
		return "", nil, verifyErr
	}
	provider, _, _ := providerDataFromStateData.Call(uintptr(data.StateData))
	if provider == 0 {
		return "", nil, errors.New("no signature provider data")
	}
	signer, _, _ := providerSignerFromChain.Call(provider, 0, 0, 0)
	if signer == 0 {
		return "", nil, errors.New("no signer")
	}
	certificate, _, _ := providerCertificateFromSigner.Call(signer, 0)
	if certificate == 0 {
		return "", nil, errors.New("no signer certificate")
	}
	// The address WinTrust returned, read as the structure it points to.
	context := (*(**providerCertificate)(unsafe.Pointer(&certificate))).certificate
	if context == nil || context.EncodedCert == nil {
		return "", nil, errors.New("no signer certificate")
	}
	size := windows.CertGetNameString(context, windows.CERT_NAME_SIMPLE_DISPLAY_TYPE, 0, nil, nil, 0)
	buffer := make([]uint16, max(size, 1))
	windows.CertGetNameString(context, windows.CERT_NAME_SIMPLE_DISPLAY_TYPE, 0, nil, &buffer[0], uint32(len(buffer)))
	// A copy: closing the state frees the context.
	encoded := slices.Clone(unsafe.Slice(context.EncodedCert, context.Length))
	return windows.UTF16ToString(buffer), encoded, nil
}
