"""Publish verified content-addressed flat assets; never apply metadata."""
import hashlib
import os
from pathlib import Path
import stat
import uuid


def sha(data): return hashlib.sha256(data).hexdigest()


def publish(record, payloads, verified, public_dir, patch_output, recheck):
    """Caller must hold the review lock and have freshly reconstructed payloads."""
    public_dir, patch_output = Path(public_dir), Path(patch_output)
    if not verified.get('reconstructed') or not verified.get('candidateSha256'):
        raise ValueError('Fresh candidate verification required')
    artifacts=record['artifacts']
    if set(payloads)!={'audio.mp3','transcript.txt','manifest.json','metadata.patch'} or any(
            sha(data)!=artifacts[name] for name,data in payloads.items()):
        raise ValueError('Candidate snapshot differs')
    if (public_dir.is_symlink() or not public_dir.is_dir() or public_dir.parent.is_symlink() or
            not patch_output.is_absolute() or patch_output.exists() or patch_output.is_symlink() or
            not patch_output.parent.is_dir() or patch_output.parent.is_symlink() or patch_output.parent.stat().st_mode & 0o077):
        raise ValueError('Unsafe publication paths')
    audio='sha256-'+artifacts['audio.mp3']+'.mp3'; text='sha256-'+artifacts['transcript.txt']+'.txt'
    old_audio=record['metadata']['src'].encode(); old_text=record['metadata']['transcript'].encode()
    patch=payloads['metadata.patch']
    if (not old_audio or not old_text or patch.count(old_audio)!=2 or patch.count(old_text)!=2 or not patch.startswith(b'*** Begin Patch\n') or
            not patch.endswith(b'*** End Patch\n')): raise ValueError('Unexpected two-repository patch')
    patch=patch.replace(old_audio,('/learning-audio/'+audio).encode()).replace(old_text,('/learning-audio/'+text).encode())
    root_fd=os.open(public_dir,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW|os.O_CLOEXEC)
    patch_fd=os.open(patch_output.parent,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW|os.O_CLOEXEC)
    def identity(path,fd):
        a=path.stat(follow_symlinks=False); b=os.fstat(fd)
        if not stat.S_ISDIR(a.st_mode) or (a.st_dev,a.st_ino)!=(b.st_dev,b.st_ino): raise ValueError('Directory changed')
    def write_noreplace(fd,name,data,mode):
        temp='.lesson-flat-'+uuid.uuid4().hex
        out=os.open(temp,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW|os.O_CLOEXEC,mode,dir_fd=fd)
        with os.fdopen(out,'wb') as f: f.write(data); f.flush(); os.fchmod(f.fileno(),mode); os.fsync(f.fileno())
        os.link(temp,name,src_dir_fd=fd,dst_dir_fd=fd,follow_symlinks=False)
        os.fsync(fd)
    def check_file(name,data):
        fd=os.open(name,os.O_RDONLY|os.O_NOFOLLOW|os.O_CLOEXEC|os.O_NONBLOCK,dir_fd=root_fd)
        try:
            info=os.fstat(fd)
            if not stat.S_ISREG(info.st_mode): raise ValueError('Unsafe asset')
            with os.fdopen(fd,'rb',closefd=False) as f: actual=f.read()
            after=os.fstat(fd); current=os.stat(name,dir_fd=root_fd,follow_symlinks=False)
            def stamp(s): return (s.st_dev,s.st_ino,s.st_size,s.st_mtime_ns,s.st_ctime_ns)
            if not stat.S_ISREG(current.st_mode) or stamp(info)!=stamp(after) or stamp(after)!=stamp(current) or actual!=data:
                raise ValueError('Asset changed')
        finally: os.close(fd)
    def ensure_asset(name,data):
        try: write_noreplace(root_fd,name,data,0o644)
        except FileExistsError: pass
        check_file(name,data)
    try:
        recheck(); identity(public_dir,root_fd); identity(patch_output.parent,patch_fd)
        ensure_asset(audio,payloads['audio.mp3'])
        check_file(audio,payloads['audio.mp3']); recheck()
        ensure_asset(text,payloads['transcript.txt'])
        check_file(audio,payloads['audio.mp3']); check_file(text,payloads['transcript.txt'])
        recheck(); identity(public_dir,root_fd); identity(patch_output.parent,patch_fd)
        check_file(audio,payloads['audio.mp3']); check_file(text,payloads['transcript.txt'])
        write_noreplace(patch_fd,patch_output.name,patch,0o600)
    finally:
        os.close(patch_fd); os.close(root_fd)
    return {'audio':audio,'transcript':text,'patchSha256':sha(patch),'metadataApplied':False,
            'orphanPolicy':'On interruption assets may remain public; never overwrite or remove them.',
            'releaseApproved':False,'humanListeningReview':False}
