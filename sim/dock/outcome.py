# How a pick or a return ended, and how close it came to failing.
#
#   pick:   ok (the tool seated on the head, out of its holder), hung (on the head, not seated: a part-turned
#           key or a tilt), left (still in its holder), dropped (neither: it fell)
#   return: ok (home in its holder, the head away), came_along (still on the head), hung, dropped, stuck (the
#           key never opened: the tool in its holder, locked to the head)
#   margins: the cell's peak (g), the key's tightest clamp while carried (N), how hard K had to push at most
#           (share of its stall), how many times K stalled (slipped), the tool's worst tilt off the head
import numpy as np

from .frames import MM


def judge(sim, act, log=None):
    s = sim.state()
    rows = sim.trace
    peak = max((abs(r.grams) for r in rows), default=0.0)
    motor = max((abs(r.motor_Nmm) for r in rows), default=0.0) / (sim.drive.stall * 1e3)
    carried = [r for r in rows if np.linalg.norm(r.tool_head) < 3 and r.tool_home[0] < -6]
    clamp = min((r.cam_N for r in carried), default=float('nan'))
    tilt = max((r.tool_tilt_deg for r in carried), default=0.0)
    head_away = s['tool_head_mm'][0] > 3 or abs(s['tool_head_mm'][2]) > 3
    if act == 'pick':
        if s['fallen']:
            verdict = 'dropped'
        elif s['seated'] and not s['in_holder']:
            verdict = 'ok'
        elif s['on_head'] and not s['in_holder']:
            verdict = 'hung'
        elif s['in_holder']:
            verdict = 'left'
        else:
            verdict = 'dropped'
    else:
        if s['fallen']:
            verdict = 'dropped'
        elif s['in_holder'] and head_away:
            verdict = 'ok'
        elif s['in_holder']:
            verdict = 'stuck'
        elif s['on_head']:
            verdict = 'came_along'
        else:
            verdict = 'hung'
    return {'verdict': verdict, 'peak_g': round(peak, 1), 'min_clamp_N': round(clamp, 2),
            'k_effort': round(motor, 2), 'max_tilt_deg': round(tilt, 2), 'key_deg': s['key_deg'],
            'k_switch': sim.k_switch(), 'holder_switch': sim.holder_switch(), 'end': s, 'log': log or {}}
