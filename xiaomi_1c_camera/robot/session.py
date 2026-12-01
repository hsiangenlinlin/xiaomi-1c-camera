#!/usr/bin/env python3
"""AUTHORIZED ROBOT CAMERA TOOL.
Install stores checksum-verified helpers in /data; runtime frames and locks stay in tmpfs.
Preparation can restart AVA and interrupt navigation. The HA app requests stationary-only preparation.
Once prepared, watch attaches during docked/cleaning/returning without restart.
unload requests restoration only when stationary; no cleaning/motion commands.
No firmware, calibration or boot-script changes. Reboot removes preparation, not installation.
"""
import argparse,hashlib,json,os,re,shlex,subprocess,sys,tarfile,tempfile,time,urllib.request,uuid
from pathlib import Path
HERE=Path(__file__).resolve().parent
I='/data/xiaomi_1c_camera';R='/tmp/xiaomi_1c_camera_runtime';HOST=None
ROBOT_URL=None
BACKUP=HERE/'private-backup'
STATIONARY_ONLY=False
PREPARE_STAGE="initial"
OPTS=[]
SSH=[]
FILES=['probe.so','relay','launch','control','supervisor.sh']
EXPECTED={
 '/usr/bin/ava':'fee0d20f3caca31cab6552aab634815d92d248c5b7f126e74e4d2704bcbc0cc4',
 '/usr/lib/libsunxicamera.so':'5e56a0d9087411023d24cae00d32ac0a74699dfaa137f935c5a27157ba99eaa1',
 '/ava/conf/p1904.conf':'5e2a9d833cdce23edfee725bfc5707c505177c4b15df68eddb3740d2ba853284',
}
CALIBRATION_FILES = ('/data/camera.yaml', '/mnt/misc/camera.yaml', '/mnt/misc/calibr_raw.png')
BACKUP_FILES = ('/ava/conf/p1904.conf', *CALIBRATION_FILES)
def remote(command,timeout=15):
 r=subprocess.run(SSH+[command],capture_output=True,timeout=timeout)
 if r.returncode:raise RuntimeError('SSH operation failed (exit %d)'%r.returncode)
 return r.stdout.decode().strip()
def robot_status():
 with urllib.request.urlopen(ROBOT_URL+'/api/v2/robot/state/attributes',timeout=8) as r:attrs=json.load(r)
 return next(x for x in attrs if x.get('__class')=='StatusStateAttribute')['value']
def pid():
 p=remote('pidof ava')
 if not p.isdigit():raise RuntimeError('requires exactly one AVA process')
 return int(p)
def prepared(p):
 return remote('if grep -q '+shlex.quote(I+'/probe.so')+' /proc/'+str(p)+'/maps; then echo yes; else echo no; fi')=='yes'
def backup_hashes(path):
    """Hash the four expected regular members without extracting private data."""
    if path.is_symlink() or not path.is_file():
        raise RuntimeError('invalid private calibration backup')
    hashes = {}
    try:
        with tarfile.open(path, 'r:') as archive:
            for member in archive:
                name = '/' + member.name.lstrip('/')
                if name not in BACKUP_FILES or name in hashes or not member.isfile() or member.size < 1:
                    raise RuntimeError('unexpected member in private calibration backup')
                digest = hashlib.sha256()
                with archive.extractfile(member) as stream:
                    for chunk in iter(lambda: stream.read(65536), b''):
                        digest.update(chunk)
                hashes[name] = digest.hexdigest()
    except (OSError, tarfile.TarError) as exc:
        raise RuntimeError('cannot read private calibration backup') from exc
    if set(hashes) != set(BACKUP_FILES):
        raise RuntimeError('incomplete private calibration backup')
    return hashes


def verify(allow_first_backup=False):
    paths = (*EXPECTED, *CALIBRATION_FILES)
    result = remote('sha256sum ' + ' '.join(map(shlex.quote, paths)))
    hashes = {}
    for line in result.splitlines():
        fields = line.split()
        if len(fields) != 2 or not re.fullmatch('[0-9a-f]{64}', fields[0]) or fields[1] in hashes:
            raise RuntimeError('invalid robot file checksums')
        hashes[fields[1]] = fields[0]
    if set(hashes) != set(paths) or any(hashes[path] != digest for path, digest in EXPECTED.items()):
        raise RuntimeError('incompatible robot firmware or configuration')

    expected_backup = {path: hashes[path] for path in BACKUP_FILES}
    baseline = BACKUP / 'calibration-baseline.tar'
    if not os.path.lexists(baseline):
        # The first timestamped 0.1.0 archive predates deployment on that robot.
        older = sorted(BACKUP.glob('[0-9]' * 8 + '-' + '[0-9]' * 6 + '.tar'))
        if older:
            baseline = older[0]
        else:
            if not allow_first_backup or remote('if test -e ' + I + ' || test -L ' + I +
                                                 '; then echo present; else echo absent; fi') != 'absent':
                raise RuntimeError('restore the original private calibration backup before continuing')
            BACKUP.mkdir(mode=0o700, parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=BACKUP) as pending:
                result = subprocess.run(SSH + ['tar -cf - ' + ' '.join(map(shlex.quote, BACKUP_FILES))],
                                        stdout=pending, stderr=subprocess.DEVNULL, timeout=15)
                pending.flush()
                if result.returncode or backup_hashes(Path(pending.name)) != expected_backup:
                    raise RuntimeError('could not verify the new private calibration backup')
                os.fsync(pending.fileno())
                try:
                    os.link(pending.name, baseline)
                except FileExistsError:
                    pass  # Verify the first complete archive even if another install created it.
    if backup_hashes(baseline) != expected_backup:
        raise RuntimeError('robot calibration differs from its private backup; installation stopped')


def asset_hashes():
 return {f:hashlib.sha256((HERE/f).read_bytes()).hexdigest() for f in FILES}
def installed(hashes):
 command='test -d '+I+' || exit 1; sha256sum '+' '.join(shlex.quote(I+'/'+f) for f in FILES)
 try:raw=remote(command)
 except RuntimeError:return False
 found={Path(line.split()[1]).name:line.split()[0] for line in raw.splitlines()}
 return found==hashes
def install():
 global PREPARE_STAGE
 PREPARE_STAGE='local_assets'
 for f in FILES:
  if not (HERE/f).is_file():raise RuntimeError('build missing: '+f)
 hashes=asset_hashes()
 PREPARE_STAGE='firmware_and_private_backup'
 verify(allow_first_backup=True)
 if installed(hashes):return False
 p=pid()
 if prepared(p):raise RuntimeError('unload the active persistent probe before updating its files')
 PREPARE_STAGE='install_directory'
 staging=I+'.new-'+uuid.uuid4().hex[:8]
 remote('mkdir -m 700 '+shlex.quote(staging))
 try:
  PREPARE_STAGE='upload'
  subprocess.run(['scp','-O',*OPTS,*[str(HERE/f) for f in FILES],HOST+':'+staging+'/'],check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=30)
  PREPARE_STAGE='upload_verify'
  raw=remote('sha256sum '+' '.join(shlex.quote(staging+'/'+f) for f in FILES))
  found={Path(line.split()[1]).name:line.split()[0] for line in raw.splitlines()}
  if found!=hashes:raise RuntimeError('upload hash mismatch')
  remote('chmod 755 '+staging+'/relay '+staging+'/launch '+staging+'/control '+staging+'/supervisor.sh; '
         'chmod 644 '+staging+'/probe.so; '
         'if test -d '+I+'.previous; then rm -f '+I+'.previous/* && rmdir '+I+'.previous; fi; '
         'if test -d '+I+'; then mv '+I+' '+I+'.previous; fi; mv '+staging+' '+I+'; '
         'if test -d '+I+'.previous; then rm -f '+I+'.previous/* && rmdir '+I+'.previous; fi')
 finally:
  try:remote('if test -d '+staging+'; then rm -f '+staging+'/*; rmdir '+staging+'; fi')
  except RuntimeError:pass
 return True
def prepare():
 global PREPARE_STAGE
 PREPARE_STAGE="pid"
 install()
 p=pid()
 PREPARE_STAGE="loaded_check"
 if prepared(p):return p
 PREPARE_STAGE="state"
 state=robot_status()
 if STATIONARY_ONLY and state not in {'docked','idle'}:raise RuntimeError('automatic preparation waits for docked/idle')
 print('首次載入鏡頭：目前狀態 '+state+'；將短暫重啟 AVA，可能中斷當下任務。',flush=True)
 PREPARE_STAGE="hashes"
 verify()
 PREPARE_STAGE="startup_environment"
 checked=remote('readlink /proc/'+str(p)+'/exe; readlink /proc/'+str(p)+"/cwd; tr '\\000' ' ' < /proc/"+str(p)+"/cmdline; echo; if tr '\\000' '\\n' < /proc/"+str(p)+"/environ | grep -q '^LD_PRELOAD='; then echo preload_exists; fi")
 if [x.strip() for x in checked.splitlines()]!=['/usr/bin/ava','/','ava -f /ava/conf/p1904.conf force']:raise RuntimeError('unexpected AVA startup environment')
 if STATIONARY_ONLY and robot_status() not in {'docked','idle'}:raise RuntimeError('state changed before preparation; no restart')
 PREPARE_STAGE="supervisor_start"
 remote('mkdir -p '+R+'; chmod 700 '+R+'; nohup sh '+I+'/supervisor.sh '+str(p)+(' stationary' if STATIONARY_ONLY else '')+' </dev/null >'+R+'/supervisor.log 2>&1 &')
 PREPARE_STAGE="probe_verification"
 for _ in range(20):
  time.sleep(1);raw=remote('pidof ava || true')
  if not raw.isdigit():continue
  current=int(raw)
  if current!=p and prepared(current):
   info=remote('if test -r '+R+'/status; then cat '+R+'/status; else echo success=0; fi')
   values=dict(part.split('=',1) for part in info.split())
   if int(values.get('success','0'))>0:return current
 raise RuntimeError('preparation not verified; inspect supervisor before further action')
def unload():
 p=pid();state=robot_status()
 if prepared(p):
  try:remote(I+'/relay check')
  except RuntimeError:raise RuntimeError('Stop the active preview before unloading')
  if state not in {'docked','paused','idle'}:raise RuntimeError('Stop viewing now if desired; unload only when stationary to preserve navigation.')
  remote('touch '+R+'/disable '+R+'/finish')
  for _ in range(20):
   time.sleep(1);raw=remote('pidof ava || true')
   if not raw.isdigit():continue
   new=int(raw)
   if new!=p and not prepared(new):break
  else:raise RuntimeError('original AVA restoration unverified; no files removed')
 verify()
 remote('if test -d '+R+'; then rm -f '+R+'/status '+R+'/status.tmp '+R+'/latest.pgm '+R+'/latest.tmp '+R+'/lease '+R+'/lease.tmp '+R+'/viewer.lock '+R+'/wrapped.pid '+R+'/restored.pid '+R+'/supervisor.log '+R+'/disable '+R+'/finish; rmdir '+R+'; fi')
 print('Camera probe unloaded; persistent helper installation retained.')
def uninstall():
 p=pid()
 if prepared(p):raise RuntimeError('unload the camera probe before uninstalling')
 remote('if test -d '+I+'; then rm -f '+I+'/probe.so '+I+'/relay '+I+'/launch '+I+'/control '+I+'/supervisor.sh; rmdir '+I+'; fi')
 print('Persistent camera helper installation removed.')
def main():
 global HOST,ROBOT_URL,OPTS,SSH,BACKUP,STATIONARY_ONLY
 ap=argparse.ArgumentParser();ap.add_argument('action',choices=['install','prepare','status','unload','uninstall']);ap.add_argument('--host',required=True);ap.add_argument('--key',type=Path,required=True);ap.add_argument('--known-hosts',type=Path,required=True);ap.add_argument('--backup-dir',type=Path);ap.add_argument('--stationary-only',action='store_true');a=ap.parse_args()
 import ipaddress
 ipaddress.IPv4Address(a.host)
 HOST='root@'+a.host;ROBOT_URL='http://'+a.host
 OPTS=['-i',str(a.key.resolve()),'-o','BatchMode=yes','-o','IdentitiesOnly=yes','-o','ConnectTimeout=8','-o','StrictHostKeyChecking=accept-new','-o','UserKnownHostsFile='+str(a.known_hosts.resolve())]
 SSH=['ssh',*OPTS,HOST]
 if a.backup_dir:BACKUP=a.backup_dir.resolve()
 STATIONARY_ONLY=a.stationary_only
 if a.action=='unload':unload();return
 if a.action=='uninstall':uninstall();return
 if a.action=='install':print('Installed.' if install() else 'Already installed.');return
 if a.action=='status':
  p=pid();print(json.dumps({'robot':robot_status(),'ava_pid':p,'prepared':prepared(p)}));return
 p=prepare()
 if a.action=='prepare':print('Ready. AVA PID '+str(p)+'. No camera capture until watch connects.');return
if __name__=='__main__':
 try:main()
 except Exception as e:
  # Only our own fixed RuntimeError messages are included; subprocess stderr is suppressed.
  reason=str(e) if type(e) is RuntimeError else type(e).__name__
  print(json.dumps({'stage':PREPARE_STAGE,'error_type':type(e).__name__,'reason':reason}),file=sys.stderr)
  raise SystemExit(1)
