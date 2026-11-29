"""Immutable asset-copy primitive; no CLI and no metadata or registry edits.

Production may call only immediately after fresh mixed verification in the
same locked process. A later release must independently review the patch.
"""
import hashlib
import ctypes
import errno
import json
import os
from pathlib import Path
import re
import stat
import tempfile
import uuid


def sha(data): return hashlib.sha256(data).hexdigest()


def bundle_name(audio_sha, transcript_sha):
    if any(not re.fullmatch(r'[0-9a-f]{64}', str(x)) for x in (audio_sha, transcript_sha)):
        raise ValueError('Invalid bundle hash')
    body = json.dumps({'audioSha256':audio_sha,'transcriptSha256':transcript_sha},sort_keys=True,separators=(',',':')).encode('ascii')
    return 'bundle-'+sha(body)


def rename_noreplace(source_fd, source, dest_fd, dest):
    """Linux atomic directory commit; unsupported kernels fail closed."""
    libc = ctypes.CDLL(None, use_errno=True)
    function = getattr(libc, 'renameat2', None)
    if function is None: raise OSError(errno.ENOSYS, 'renameat2 unavailable')
    function.argtypes = (ctypes.c_int,ctypes.c_char_p,ctypes.c_int,ctypes.c_char_p,ctypes.c_uint)
    function.restype = ctypes.c_int
    if function(source_fd, os.fsencode(source), dest_fd, os.fsencode(dest), 1) != 0:
        code=ctypes.get_errno(); raise OSError(code, os.strerror(code))


def read_pinned(path, expected):
    """Read once, hash those bytes, and reject file replacement during the read."""
    path = Path(path)
    before = path.lstat()
    if not stat.S_ISREG(before.st_mode):
        raise ValueError('Evidence must be a regular non-symlink file')
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        opened = os.fstat(fd)
        if not stat.S_ISREG(opened.st_mode) or (before.st_dev, before.st_ino) != (opened.st_dev, opened.st_ino):
            raise ValueError('Evidence identity changed')
        with os.fdopen(fd, 'rb', closefd=False) as stream:
            data = stream.read()
        after = os.fstat(fd)
        current = path.lstat()
        identity = lambda s: (s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns)
        if identity(before) != identity(opened) or identity(opened) != identity(after) or identity(after) != identity(current):
            raise ValueError('Evidence changed during read')
        if sha(data) != expected:
            raise ValueError('Evidence hash mismatch')
        return data
    finally:
        os.close(fd)


def ready_link(source_fd, temp, bundle_fd, ready):
    """Return (visibility, uncertain) even when link reports an ambiguous error."""
    try:
        os.link(temp,'ready.json',src_dir_fd=source_fd,dst_dir_fd=bundle_fd,follow_symlinks=False)
        return True, False
    except OSError:
        try:
            marker=os.open('ready.json',os.O_RDONLY|os.O_NOFOLLOW|os.O_CLOEXEC,dir_fd=bundle_fd)
        except FileNotFoundError:
            raise
        except OSError:
            return None, True
        try:
            actual=os.fstat(marker)
            expected=os.stat(temp,dir_fd=source_fd,follow_symlinks=False)
            with os.fdopen(marker,'rb',closefd=False) as stream: contents=stream.read()
            current=os.stat('ready.json',dir_fd=bundle_fd,follow_symlinks=False)
            if (stat.S_ISREG(actual.st_mode) and (actual.st_dev,actual.st_ino)==(expected.st_dev,expected.st_ino)
                    and (current.st_dev,current.st_ino)==(actual.st_dev,actual.st_ino) and contents==ready):
                return True, True
            return None, True
        except OSError:
            return None, True
        finally:
            os.close(marker)


def recover_ready(directory, bundle, patch_output, data, artifacts, candidate_check):
    """Finish only a fully reverified previously committed unready bundle."""
    directory, patch_output = Path(directory), Path(patch_output)
    if (directory.is_symlink() or not directory.is_dir() or directory.parent.is_symlink() or
            not patch_output.is_absolute() or patch_output.is_symlink() or
            not patch_output.parent.is_dir() or patch_output.parent.is_symlink() or
            patch_output.parent.stat().st_mode & 0o077 or
            (patch_output.exists() and (not patch_output.is_file() or patch_output.stat().st_mode & 0o077))):
        raise ValueError('Unsafe recovery inputs')
    root_fd=os.open(directory,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW|os.O_CLOEXEC)
    parent_fd=os.open(directory.parent,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW|os.O_CLOEXEC)
    bundle_fd=-1; patch_dir_fd=-1; committed_ready=False; durability_errors=[]
    try:
        try:
            bundle_fd=os.open(bundle,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW|os.O_CLOEXEC,dir_fd=root_fd)
        except OSError as exc:
            raise ValueError('Unsafe recovery bundle') from exc
        identity=lambda st:(st.st_dev,st.st_ino)
        initial=os.fstat(bundle_fd)
        names={'audio.mp3','transcript.txt','manifest.json'}
        patch_ready=patch_output.exists()
        def check():
            candidate_check()
            root_path=directory.stat(follow_symlinks=False); root_open=os.fstat(root_fd)
            parent_path=directory.parent.stat(follow_symlinks=False); parent_open=os.fstat(parent_fd)
            if (not stat.S_ISDIR(root_path.st_mode) or not stat.S_ISDIR(parent_path.st_mode) or
                    identity(root_path)!=identity(root_open) or identity(parent_path)!=identity(parent_open)):
                raise ValueError('Recovery directory changed')
            current=os.stat(bundle,dir_fd=root_fd,follow_symlinks=False)
            if (not stat.S_ISDIR(current.st_mode) or identity(current)!=identity(initial) or
                    identity(os.fstat(bundle_fd))!=identity(initial) or set(os.listdir(bundle_fd))!=names):
                raise ValueError('Recovery bundle changed or already ready')
            for name in names:
                fd=os.open(name,os.O_RDONLY|os.O_NOFOLLOW|os.O_CLOEXEC,dir_fd=bundle_fd)
                try:
                    if not stat.S_ISREG(os.fstat(fd).st_mode): raise ValueError('Unsafe recovery asset')
                    with os.fdopen(fd,'rb',closefd=False) as f: payload=f.read()
                    if payload!=data[name] or sha(payload)!=artifacts[name]: raise ValueError('Recovery asset differs')
                finally: os.close(fd)
            if patch_ready:
                if read_pinned(patch_output,artifacts['metadata.patch'])!=data['metadata.patch']:
                    raise ValueError('Recovery patch differs')
            elif patch_output.exists() or patch_output.is_symlink():
                raise ValueError('Recovery patch appeared during verification')
        check()
        if not patch_ready:
            patch_dir_fd=os.open(patch_output.parent,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW|os.O_CLOEXEC)
            parent_stat=patch_output.parent.stat(follow_symlinks=False); opened_parent=os.fstat(patch_dir_fd)
            if identity(parent_stat)!=identity(opened_parent) or opened_parent.st_mode & 0o077:
                raise ValueError('Recovery patch parent changed')
            patch_temp='.lesson-patch-'+uuid.uuid4().hex
            fd=os.open(patch_temp,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW|os.O_CLOEXEC,0o600,dir_fd=patch_dir_fd)
            with os.fdopen(fd,'wb') as f:
                f.write(data['metadata.patch']); f.flush(); os.fsync(f.fileno())
            os.fsync(patch_dir_fd)
            if read_pinned(patch_output.parent/patch_temp,artifacts['metadata.patch'])!=data['metadata.patch']:
                raise ValueError('Recovery temporary patch differs')
            check()
            current_parent=patch_output.parent.stat(follow_symlinks=False)
            if identity(current_parent)!=identity(os.fstat(patch_dir_fd)): raise ValueError('Recovery patch parent changed')
            os.link(patch_temp,patch_output.name,src_dir_fd=patch_dir_fd,dst_dir_fd=patch_dir_fd,follow_symlinks=False)
            os.fsync(patch_dir_fd)
            patch_ready=True
            check()
        ready=json.dumps({'manifestSha256':bundle.removeprefix('bundle-')},sort_keys=True,separators=(',',':')).encode('utf-8')
        temp='.lesson-ready-'+uuid.uuid4().hex
        fd=os.open(temp,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW|os.O_CLOEXEC,0o600,dir_fd=parent_fd)
        with os.fdopen(fd,'wb') as f:
            f.write(ready); f.flush(); os.fchmod(f.fileno(),0o644); os.fsync(f.fileno())
        os.fsync(parent_fd)
        if read_pinned(directory.parent/temp,sha(ready))!=ready: raise ValueError('Recovery marker changed')
        check()
        os.fchmod(bundle_fd,0o755); os.fsync(bundle_fd)
        visibility, link_uncertain=ready_link(parent_fd,temp,bundle_fd,ready)
        committed_ready=True
        if link_uncertain: durability_errors.append('ready-link-ambiguous')
        for fd in (bundle_fd,root_fd,parent_fd):
            try: os.fsync(fd)
            except OSError: durability_errors.append('fsync')
    finally:
        for fd in (patch_dir_fd,bundle_fd,parent_fd,root_fd):
            if fd < 0: continue
            try: os.close(fd)
            except OSError:
                if not committed_ready: raise
                durability_errors.append('close')
    return {'bundleName':bundle,'assetNames':sorted(names),'patchSha256':artifacts['metadata.patch'],
            'readyMarkerSha256':sha(ready),'publicAssetsInstalled':True,'recovered':True,
            'visibilityCommitted':visibility,'durabilityUncertain':bool(durability_errors),
            'reconcileRequired':bool(durability_errors), 'durabilityErrors':durability_errors,
            'metadataApplied':False,'registryUpdated':False,'humanListeningReview':False}


def install_immutable(directory, name, data):
    directory = Path(directory)
    if (directory.is_symlink() or not directory.is_dir() or Path(name).name != name or
            not re.fullmatch(r'[a-z0-9][a-z0-9.-]{0,120}\.(mp3|txt)', name)):
        raise ValueError('Unsafe public directory or asset name')
    target = directory/name
    fd, temporary = tempfile.mkstemp(prefix='.lesson-asset-', dir=directory)
    try:
        with os.fdopen(fd, 'wb') as f:
            f.write(data); f.flush(); os.fsync(f.fileno()); os.fchmod(f.fileno(), 0o644)
        try:
            os.link(temporary, target, follow_symlinks=False)
        except FileExistsError:
            if target.is_symlink() or not target.is_file() or target.read_bytes() != data:
                raise ValueError('Refusing to overwrite a different public asset')
        if target.is_symlink() or not target.is_file() or target.read_bytes() != data:
            raise ValueError('Public asset differs after installation')
    finally:
        os.unlink(temporary)
    return target


def publish(candidate_path, candidate_sha, verified_record, public_dir, patch_output, recheck):
    """Commit two immutable assets together; never overwrite a preexisting bundle."""
    candidate_path, patch_output = Path(candidate_path), Path(patch_output)
    candidate_bytes = read_pinned(candidate_path, candidate_sha)
    record = json.loads(candidate_bytes); artifacts = record.get('artifacts')
    if (verified_record.get('candidateSha256') != candidate_sha or verified_record.get('reconstructed') is not True or
            not isinstance(artifacts, dict) or set(artifacts) != {'audio.mp3','transcript.txt','manifest.json','metadata.patch'}):
        raise ValueError('Fresh in-process candidate reconstruction required')
    names = ['audio.mp3','transcript.txt','manifest.json']
    if set(artifacts) != set(names+['metadata.patch']):
        raise ValueError('Candidate asset set invalid')
    data = {}
    for name in artifacts:
        if Path(name).name != name: raise ValueError('Unsafe candidate artifact name')
        path = candidate_path.parent/name
        data[name] = read_pinned(path, artifacts[name])
    bundle = bundle_name(artifacts['audio.mp3'], artifacts['transcript.txt'])
    manifest = json.dumps({'audioSha256':artifacts['audio.mp3'],'transcriptSha256':artifacts['transcript.txt']},sort_keys=True,separators=(',',':')).encode('utf-8')
    metadata = record.get('metadata')
    if (data['manifest.json'] != manifest or sha(manifest) != bundle.removeprefix('bundle-') or
            record.get('bundleName') != bundle or record.get('mp3Sha256') != artifacts['audio.mp3'] or
            not isinstance(metadata,dict) or metadata.get('src') != '/learning-audio/'+bundle+'/audio.mp3' or
            metadata.get('transcript') != '/learning-audio/'+bundle+'/transcript.txt' or
            ('/learning-audio/'+bundle+'/audio.mp3').encode() not in data['metadata.patch'] or
            ('/learning-audio/'+bundle+'/transcript.txt').encode() not in data['metadata.patch']):
        raise ValueError('Bundle hashes, metadata or patch differ')
    def check():
        if (read_pinned(candidate_path, candidate_sha) != candidate_bytes or
                any(read_pinned(candidate_path.parent/n, artifacts[n]) != data[n] for n in artifacts)):
            raise ValueError('Candidate changed during publication')
        recheck()
    check()
    directory = Path(public_dir)
    if directory.is_symlink() or not directory.is_dir() or directory.parent.is_symlink(): raise ValueError('Unsafe public directory')
    target=directory/bundle
    if target.exists() or target.is_symlink():
        # Recovery is possible only when the final patch already exists and is
        # byte-identical; fresh same-process verification remains mandatory.
        return recover_ready(directory,bundle,patch_output,data,artifacts,check)
    if (patch_output.exists() or patch_output.is_symlink() or not patch_output.is_absolute() or
            not patch_output.parent.is_dir() or patch_output.parent.is_symlink() or patch_output.parent.stat().st_mode & 0o077):
        raise ValueError('A new private patch path is required')
    # Stage outside the served root on the same filesystem; leave failed stages
    # private for audit/recovery rather than removing any unknown data.
    stage_path = Path(tempfile.mkdtemp(prefix='.lesson-bundle-', dir=directory.parent))
    os.chmod(stage_path, 0o700)
    if stage_path.stat().st_dev != directory.stat().st_dev: raise ValueError('Atomic commit requires same filesystem')
    stage_fd = os.open(stage_path, os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW|os.O_CLOEXEC)
    parent_fd = os.open(directory.parent, os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW|os.O_CLOEXEC)
    dest_fd = os.open(directory, os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW|os.O_CLOEXEC)
    patch_dir_fd = -1; committed_ready=False; durability_errors=[]
    try:
        for name in names:
            fd = os.open(name, os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW|os.O_CLOEXEC, 0o600, dir_fd=stage_fd)
            with os.fdopen(fd,'wb') as f:
                f.write(data[name]); f.flush(); os.fchmod(f.fileno(),0o644); os.fsync(f.fileno())
        os.fsync(stage_fd)
        if any(read_pinned(stage_path/n,artifacts[n]) != data[n] for n in names): raise ValueError('Staged bytes differ')
        check()
        # Revalidate opened directory identities immediately before commit.
        for path, fd in ((directory,dest_fd),(directory.parent,parent_fd),(stage_path,stage_fd)):
            here=path.stat(follow_symlinks=False); opened=os.fstat(fd)
            if not stat.S_ISDIR(here.st_mode) or (here.st_dev,here.st_ino)!=(opened.st_dev,opened.st_ino):
                raise ValueError('Directory changed during publication')
        patch_dir_fd=os.open(patch_output.parent,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW|os.O_CLOEXEC)
        parent_stat=patch_output.parent.stat(follow_symlinks=False); opened_parent=os.fstat(patch_dir_fd)
        if (parent_stat.st_dev,parent_stat.st_ino)!=(opened_parent.st_dev,opened_parent.st_ino) or opened_parent.st_mode & 0o077:
            raise ValueError('Patch parent changed')
        patch_temp='.lesson-patch-'+uuid.uuid4().hex
        fd = os.open(patch_temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=patch_dir_fd)
        with os.fdopen(fd, 'wb') as f: f.write(data['metadata.patch']); f.flush(); os.fsync(f.fileno())
        os.fsync(patch_dir_fd)
        check()
        # Recheck every payload and manifest immediately before rename. Mode
        # bits are not a safety gate: the serving route must independently
        # verify the canonical manifest and both content hashes on every read.
        if set(os.listdir(stage_fd)) != set(names): raise ValueError('Unexpected staged bundle contents')
        for name in names:
            if read_pinned(stage_path/name,artifacts[name]) != data[name]: raise ValueError('Staged bytes changed')
        stage_stat=stage_path.stat(follow_symlinks=False); opened_stage=os.fstat(stage_fd)
        if (not stat.S_ISDIR(stage_stat.st_mode) or
                (stage_stat.st_dev,stage_stat.st_ino)!=(opened_stage.st_dev,opened_stage.st_ino)):
            raise ValueError('Staged directory changed')
        rename_noreplace(parent_fd,stage_path.name,dest_fd,bundle)
        committed = os.stat(bundle,dir_fd=dest_fd,follow_symlinks=False); opened = os.fstat(stage_fd)
        if not stat.S_ISDIR(committed.st_mode) or (committed.st_dev,committed.st_ino)!=(opened.st_dev,opened.st_ino):
            raise ValueError('Committed directory identity differs')
        if set(os.listdir(stage_fd)) != set(names): raise ValueError('Unexpected committed bundle contents')
        for name in names:
            fd=os.open(name,os.O_RDONLY|os.O_NOFOLLOW|os.O_CLOEXEC,dir_fd=stage_fd)
            try:
                info=os.fstat(fd)
                if not stat.S_ISREG(info.st_mode): raise ValueError('Unsafe committed asset')
                with os.fdopen(fd,'rb',closefd=False) as f: payload=f.read()
                if payload != data[name] or sha(payload) != artifacts[name]: raise ValueError('Committed asset differs')
            finally: os.close(fd)
        # Finalize the private patch only after verifying every committed byte
        # and the live provenance; even a same-UID route can see the directory.
        check()
        patch_data=read_pinned(patch_output.parent/patch_temp,artifacts['metadata.patch'])
        if patch_data != data['metadata.patch']: raise ValueError('Temporary patch differs')
        parent_stat=patch_output.parent.stat(follow_symlinks=False); opened_parent=os.fstat(patch_dir_fd)
        if (parent_stat.st_dev,parent_stat.st_ino)!=(opened_parent.st_dev,opened_parent.st_ino):
            raise ValueError('Patch parent changed')
        os.link(patch_temp,patch_output.name,src_dir_fd=patch_dir_fd,dst_dir_fd=patch_dir_fd,follow_symlinks=False)
        if read_pinned(patch_output,artifacts['metadata.patch']) != data['metadata.patch']:
            raise ValueError('Final patch differs')
        os.fsync(patch_dir_fd)
        # The route does not serve a bundle without this canonical final marker,
        # even to a same-UID or root server. The marker is linked only after
        # the complete payload, provenance, and private final patch checks.
        check()
        if read_pinned(patch_output,artifacts['metadata.patch']) != data['metadata.patch']:
            raise ValueError('Final patch changed before ready')
        ready = json.dumps({'manifestSha256':sha(manifest)},sort_keys=True,separators=(',',':')).encode('utf-8')
        ready_temp='.lesson-ready-'+uuid.uuid4().hex
        fd=os.open(ready_temp,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW|os.O_CLOEXEC,0o600,dir_fd=parent_fd)
        with os.fdopen(fd,'wb') as f:
            f.write(ready); f.flush(); os.fchmod(f.fileno(),0o644); os.fsync(f.fileno())
        os.fsync(parent_fd)
        if read_pinned(directory.parent/ready_temp,sha(ready)) != ready: raise ValueError('Ready marker changed')
        os.fchmod(stage_fd,0o755); os.fsync(stage_fd)
        visibility, link_uncertain=ready_link(parent_fd,ready_temp,stage_fd,ready)
        committed_ready=True
        if link_uncertain: durability_errors.append('ready-link-ambiguous')
        for fd in (stage_fd,dest_fd,parent_fd):
            try: os.fsync(fd)
            except OSError: durability_errors.append('fsync')
    finally:
        for fd in (patch_dir_fd,stage_fd,parent_fd,dest_fd):
            if fd < 0: continue
            try: os.close(fd)
            except OSError:
                if not committed_ready: raise
                durability_errors.append('close')
    return {'bundleName':bundle, 'assetNames':names, 'patchSha256':sha(data['metadata.patch']), 'publicAssetsInstalled':True,
            'readyMarkerSha256':sha(ready),
            'visibilityCommitted':visibility, 'durabilityUncertain':bool(durability_errors),
            'reconcileRequired':bool(durability_errors), 'durabilityErrors':durability_errors,
            'metadataApplied':False, 'registryUpdated':False, 'humanListeningReview':False}
