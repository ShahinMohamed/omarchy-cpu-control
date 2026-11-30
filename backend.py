#!/usr/bin/python3
"""Manual thermal tuning. Never runs user-owned code as root."""
import fcntl
import glob
import json
import hashlib
import re
import math
import os
from pathlib import Path
import subprocess
import sys

BOOT = Path('/proc/sys/kernel/random/boot_id').read_text().strip()
STATE = Path(os.environ.get('XDG_STATE_HOME', str(Path.home() / '.local/state'))) / 'omarchy-thermal'

FIELDS = {
    'tctl-temp': (60, 95), 'apu-skin-temp': (20, 95),
    'stapm-limit': (5000, 80000), 'fast-limit': (5000, 80000), 'slow-limit': (5000, 80000),
    'stapm-time': (1, 3600), 'slow-time': (1, 3600),
    'vrm-current': (1000, 180000), 'vrmmax-current': (1000, 180000),
    'vrmsoc-current': (1000, 180000), 'vrmsocmax-current': (1000, 180000),
}


def validate_config(config):
    if not isinstance(config, dict) or set(config) != set(FIELDS):
        raise RuntimeError('Preset must contain exactly the listed settings.')
    result = {k: bounded(config[k], *bounds) for k, bounds in FIELDS.items()}
    if result['fast-limit'] < max(result['slow-limit'], result['stapm-limit']):
        raise RuntimeError('Fast power must be at least slow and STAPM power.')
    return result


def custom_presets():
    try:
        path = STATE / 'presets.json'
        if path.stat().st_size > 100000:
            return []
        items = json.loads(path.read_text())
        if not isinstance(items, list) or len(items) > 25:
            return []
        result = []
        for item in items:
            if not isinstance(item, dict) or not re.fullmatch(r'custom-[a-f0-9]{12}', item.get('id', '')):
                continue
            name = item.get('name', '')
            if not isinstance(name, str) or not 1 <= len(name) <= 40:
                continue
            result.append({'id': item['id'], 'name': name, 'builtin': False, 'config': validate_config({k:v for k,v in item['config'].items() if k != 'chtc-temp'})})
        return result
    except (OSError, ValueError, KeyError, RuntimeError):
        return []


def presets():
    builtins = json.loads(Path(__file__).with_name('presets.json').read_text())
    return builtins + custom_presets()


def save_custom(items):
    STATE.mkdir(parents=True, exist_ok=True, mode=0o700)
    path = STATE / 'presets.tmp'
    path.write_text(json.dumps(items))
    path.chmod(0o600)
    path.replace(STATE / 'presets.json')


def supported_flags():
    return set(re.findall(r'--([a-z][a-z0-9-]+)(?:=|\s)', run(['/usr/bin/ryzenadj', '--help']))) if Path('/usr/bin/ryzenadj').exists() else set()


def parse_config(raw):
    result = {}
    for line in raw.splitlines():
        cells = [x.strip() for x in line.split('|')]
        if len(cells) >= 5 and cells[3] in FIELDS:
            value = number(cells[2])
            if value is not None and value > 0:
                key = cells[3]
                scale = 1000 if key.endswith('-limit') or key.endswith('-current') else 1
                result[key] = round(value * scale)
    return result


def read_config():
    return parse_config(run(['/usr/bin/ryzenadj', '--info'], privileged=True))


def apply_config(config, label, state, restoring=False):
    supported = supported_flags()
    sent = {k: v for k, v in config.items() if k in supported}
    if not sent:
        raise RuntimeError('No supported settings in this preset.')
    before = read_config()
    if not all(k in before for k in ('tctl-temp', 'slow-limit', 'fast-limit')):
        raise RuntimeError('Could not read CPU limits. Nothing changed.')
    baseline = state.get('originalConfig') or dict(before)
    original = state.get('cpuOriginal')
    if original and not state.get('originalConfig'):
        baseline.update({'tctl-temp': round(original['temp']), 'slow-limit': round(original['slow']*1000), 'fast-limit': round(original['fast']*1000)})
    state['originalConfig'] = baseline
    state.setdefault('cpuOriginal', {'temp': before['tctl-temp'], 'slow': before['slow-limit']/1000, 'fast': before['fast-limit']/1000})
    state['presetAttempt'] = {'name': label, 'status': 'pending', 'message': 'Applying ' + label, 'requested': config}
    save(state)
    args = ['/usr/bin/ryzenadj'] + [f'--{k}={v}' for k, v in sent.items()]
    error = ''
    try:
        output = run(args, privileged=True)
        if any(word in output.lower() for word in ('not supported', 'rejected', 'failed to')):
            error = output.strip()[-700:]
    except RuntimeError as e:
        error = str(e)
    try:
        after = read_config()
    except RuntimeError as e:
        after = {}
        error = (error + ' Readback failed: ' + str(e)).strip()
    if all(k in after for k in ('tctl-temp', 'slow-limit', 'fast-limit')):
        state['cpuLimits'] = {'temp': after['tctl-temp'], 'slow': after['slow-limit']/1000, 'fast': after['fast-limit']/1000}
    mismatched = [k for k,v in sent.items() if k in after and abs(after[k]-v) > max(1, v*0.005)]
    unread = [k for k in sent if k not in after]
    skipped = [k for k in config if k not in supported]
    verified = len(sent) - len(mismatched) - len(unread)
    message = f'{label}: verified {verified}/{len(sent)} settings.'
    if skipped:
        message += ' Unsupported: ' + ', '.join('--'+k for k in skipped) + '.'
    if mismatched:
        message += ' Firmware mismatch: ' + ', '.join(mismatched) + '.'
    if unread:
        message += ' No readback: ' + ', '.join(unread) + '.'
    if error:
        message += ' ' + error
    complete = not error and not mismatched and not unread
    state['presetAttempt'].update(status='verified' if complete else 'partial', message=message, readback=after)
    if complete:
        state['activePreset'] = label
    else:
        state['activePreset'] = None
    save(state)
    return {'message': message, 'warning': not complete or bool(skipped)}


def run(args, privileged=False):
    cmd = (['/usr/bin/pkexec'] if privileged else []) + args
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=90 if privileged else 8,
                           env={**os.environ, 'LC_ALL': 'C'})
    except subprocess.TimeoutExpired:
        raise RuntimeError('Command timed out; refresh readings before trying again.')
    if p.returncode:
        msg = (p.stderr or p.stdout).strip()[-700:]
        raise RuntimeError(msg or 'Authorization cancelled or command failed.')
    return p.stdout


def number(value):
    try:
        v = float(value)
        return v if math.isfinite(v) else None
    except (TypeError, ValueError):
        return None


def bounded(value, lo, hi):
    n = number(value)
    if n is None or n != int(n) or not lo <= n <= hi:
        raise RuntimeError(f'Value must be a whole number between {lo} and {hi}.')
    return int(n)


def load():
    try:
        data = json.loads((STATE / 'session.json').read_text())
        return data if data.get('boot') == BOOT else {'boot': BOOT}
    except (OSError, ValueError, AttributeError):
        return {'boot': BOOT}


def save(data):
    STATE.mkdir(parents=True, exist_ok=True, mode=0o700)
    temp = STATE / 'session.tmp'
    temp.write_text(json.dumps(data))
    temp.chmod(0o600)
    temp.replace(STATE / 'session.json')


def cpu_temp():
    for item in glob.glob('/sys/class/hwmon/hwmon*'):
        p = Path(item)
        try:
            if (p / 'name').read_text().strip() == 'k10temp':
                return round(float((p / 'temp1_input').read_text()) / 1000, 1)
        except (OSError, ValueError):
            pass
    return None


def cpu_info():
    if not Path('/usr/bin/ryzenadj').exists():
        raise RuntimeError('RyzenAdj is not installed. Use Install CPU support.')
    raw = run(['/usr/bin/ryzenadj', '--info'], privileged=True)
    result = {}
    for line in raw.splitlines():
        cells = [x.strip() for x in line.split('|')]
        if len(cells) >= 4:
            key = cells[1]
            val = number(cells[2])
            if val is not None:
                result[key] = val
    values = {'temp': result.get('THM LIMIT CORE'), 'slow': result.get('PPT LIMIT SLOW'),
              'fast': result.get('PPT LIMIT FAST')}
    if any(v is None for v in values.values()):
        raise RuntimeError('Could not read CPU limits. No settings were changed.')
    bounded(values['temp'], 60, 110)
    for key in ('slow', 'fast'):
        if not 5 <= values[key] <= 100:
            raise RuntimeError('CPU power readings outside expected range; no settings changed.')
    return values


def snapshot():
    state = load()
    return {'cpuTemp': cpu_temp(), 'cpuAvailable': Path('/usr/bin/ryzenadj').exists(),
            'cpuLimits': state.get('cpuLimits'), 'cpuOriginal': state.get('cpuOriginal'),
            'presets': presets(), 'supportedFlags': sorted(supported_flags()),
            'presetAttempt': state.get('presetAttempt'), 'activePreset': state.get('activePreset')}


def action(request):
    name = request.get('action')
    if name == 'status':
        return snapshot()
    state = load()
    if name == 'save-preset':
        label = request.get('name', '')
        if not isinstance(label, str) or not 1 <= len(label.strip()) <= 40 or any(ord(c) < 32 for c in label):
            raise RuntimeError('Use a preset name of 1–40 characters.')
        label = label.strip()
        if label.lower() in ('balanced', 'performance', 'extreme', 'manual'):
            raise RuntimeError('Choose a different name for your custom preset.')
        config = validate_config(request.get('config'))
        ident = 'custom-' + hashlib.sha256(label.casefold().encode()).hexdigest()[:12]
        items = [p for p in custom_presets() if p['id'] != ident]
        if len(items) >= 25:
            raise RuntimeError('Maximum 25 custom presets.')
        items.append({'id': ident, 'name': label, 'builtin': False, 'config': config})
        save_custom(items)
        return {'message': 'Preset saved.', 'savedId': ident}
    if name == 'delete-preset':
        ident = request.get('id')
        items = custom_presets()
        if not any(p['id'] == ident for p in items):
            raise RuntimeError('Select a custom preset to delete.')
        save_custom([p for p in items if p['id'] != ident])
        return {'message': 'Preset deleted.'}
    if name == 'apply-preset':
        config = validate_config(request.get('config'))
        label = request.get('name', 'Custom')
        if not isinstance(label, str) or not 1 <= len(label) <= 40:
            raise RuntimeError('Invalid preset name.')
        return apply_config(config, label, state)
    if name == 'restore-cpu' and state.get('originalConfig'):
        baseline = state['originalConfig']
        if not isinstance(baseline, dict) or any(k not in FIELDS or number(v) is None or not 0 <= v <= (200000 if k.endswith('-current') else 120000) for k,v in baseline.items()):
            raise RuntimeError('Invalid recovery limits; reboot to restore firmware defaults.')
        return apply_config(baseline, 'Original', state, restoring=True)
    if name == 'inspect-cpu':
        limits = cpu_info()
        state['cpuLimits'] = limits
        save(state)
        return {'message': 'CPU limits read. Nothing changed.'}
    if name in ('apply-cpu', 'restore-cpu'):
        before = cpu_info()
        original = state.get('cpuOriginal') or before
        if name == 'restore-cpu':
            if not state.get('cpuOriginal'):
                raise RuntimeError('No original CPU limits saved for this boot.')
            target = original
        else:
            target = {'temp': bounded(request.get('temp'), 75, 95)}
            if request.get('limitPower'):
                slow = bounded(request.get('slow'), 15, 45)
                fast = bounded(request.get('fast'), 15, 54)
                if fast < slow:
                    raise RuntimeError('Boost power must be at least sustained power.')
                # Do not increase firmware power limits from the captured baseline.
                if slow > original['slow'] or fast > original['fast']:
                    raise RuntimeError('Choose power limits no higher than the original CPU limits.')
                target.update(slow=slow, fast=fast)
        temp = bounded(target['temp'], 60, 110)
        args = ['/usr/bin/ryzenadj', f'--tctl-temp={temp}']
        for key, flag in [('slow', '--slow-limit='), ('fast', '--fast-limit=')]:
            if key in target:
                value = number(target[key])
                if value is None or not 5 <= value <= 100:
                    raise RuntimeError('Invalid saved CPU power limit.')
                args.append(flag + str(round(value * 1000)))
        state['cpuOriginal'] = original
        save(state)  # Preserve recovery values even if applying or verification fails.
        run(args, privileged=True)
        after = cpu_info()
        state['cpuLimits'] = after
        state['presetAttempt'] = None
        state['activePreset'] = 'Original' if name == 'restore-cpu' else 'Manual'
        save(state)
        if any(abs(after[k] - target[k]) > 0.6 for k in target):
            raise RuntimeError('CPU limits did not match the request. Firmware may override them. Refresh or restore before continuing.')
        return {'message': 'CPU limits applied and verified.' if name == 'apply-cpu' else 'Original CPU limits restored and verified.'}
    raise RuntimeError('Unknown action.')


def main():
    try:
        request = json.loads(sys.argv[1]) if len(sys.argv) == 2 else {'action': 'status'}
        if not isinstance(request, dict):
            raise RuntimeError('Invalid request.')
        # Monitoring only reads sensors and atomically saved state. It must not
        # contend with another monitor or an authorization prompt for a write.
        if request.get('action') == 'status':
            result = action(request)
        else:
            STATE.mkdir(parents=True, exist_ok=True, mode=0o700)
            with (STATE / 'request.lock').open('w') as lock:
                try:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    raise RuntimeError('Another tuning change is running. Finish its authorization first.')
                result = action(request)
        print(json.dumps({'ok': True, **result}, allow_nan=False))
    except (RuntimeError, ValueError, OSError, KeyError) as e:
        print(json.dumps({'ok': False, 'error': str(e)[:900]}))


if __name__ == '__main__':
    main()
