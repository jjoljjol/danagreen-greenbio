#!/usr/bin/env python3
"""Run a long CPU/IO command with a Tctl SIGSTOP/SIGCONT thermal guard."""
import argparse, os, signal, subprocess, sys, time
from pathlib import Path

def tctl_c():
    try:
        return int(Path('/sys/class/hwmon/hwmon5/temp1_input').read_text().strip()) / 1000.0
    except Exception:
        return None

ap = argparse.ArgumentParser()
ap.add_argument('--limit', type=float, default=85.0)
ap.add_argument('--resume', type=float, default=80.0)
ap.add_argument('--abort', type=float, default=95.0)
ap.add_argument('--summary', default=None)
ap.add_argument('--docker-name', default=None)
ap.add_argument('cmd', nargs=argparse.REMAINDER)
a = ap.parse_args()
cmd = a.cmd[1:] if a.cmd and a.cmd[0] == '--' else a.cmd
if not cmd:
    raise SystemExit('no command')
p = subprocess.Popen(cmd, start_new_session=True)
paused = False
abort_high = 0
pause_count = 0
pause_s = 0.0
peak = 0.0
t_start = time.time()
try:
    while p.poll() is None:
        t = tctl_c()
        if t is not None and t > peak:
            peak = t
        if t is not None:
            if a.abort > 0 and t >= a.abort:
                abort_high += 1
                if not paused:
                    os.killpg(p.pid, signal.SIGSTOP)
                    if a.docker_name:
                        subprocess.run(['docker', 'pause', a.docker_name], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                    paused = True
                    pause_count += 1
                if abort_high >= 2:
                    print(f'[thermal-guard] ABORT Tctl={t:.1f}C >= {a.abort:.1f}C (confirmed 2 consecutive samples)', flush=True)
                    if a.docker_name:
                        subprocess.run(['docker', 'kill', a.docker_name], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                    os.killpg(p.pid, signal.SIGTERM)
                    time.sleep(1)
                    os.killpg(p.pid, signal.SIGKILL)
                    p.wait()
                    break
                print(f'[thermal-guard] ABORT_WARN Tctl={t:.1f}C >= {a.abort:.1f}C (paused; confirm next sample)', flush=True)
            else:
                abort_high = 0
                if not paused and t >= a.limit:
                    os.killpg(p.pid, signal.SIGSTOP)
                    if a.docker_name:
                        subprocess.run(['docker', 'pause', a.docker_name], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                    paused = True
                    pause_count += 1
                    print(f'[thermal-guard] PAUSE Tctl={t:.1f}C >= {a.limit:.1f}C', flush=True)
                elif paused and t <= a.resume:
                    if a.docker_name:
                        subprocess.run(['docker', 'unpause', a.docker_name], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                    os.killpg(p.pid, signal.SIGCONT)
                    paused = False
                    print(f'[thermal-guard] RESUME Tctl={t:.1f}C <= {a.resume:.1f}C', flush=True)
        time.sleep(1.0)
finally:
    if p.poll() is None:
        os.killpg(p.pid, signal.SIGTERM)
        p.wait()
rc = p.returncode
elapsed = time.time() - t_start
summary = {'rc': rc, 'wall_s': round(elapsed, 2), 'peak_tctl_c': round(peak, 1),
           'pause_count': pause_count}
print(f'[thermal-guard] SUMMARY {summary}', flush=True)
if a.summary:
    Path(a.summary).write_text(__import__('json').dumps(summary, indent=2))
raise SystemExit(rc)
