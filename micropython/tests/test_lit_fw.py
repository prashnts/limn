# LIT's firmware (limn_lit.py) on the rig (lit_rig.py): what each incident taught, as tests.
#   env -u VIRTUAL_ENV uv run pytest micropython/tests/test_lit_fw.py
import pytest

from lit_rig import Rig, Reset, Device

TOUCH, ARMED, CAL, SUM_OK, TARING, RAIL = 0x01, 0x02, 0x04, 0x08, 0x20, 0x40
FULL = (1 << 23) - 1


def grams(rig):
    return rig.fw.CELL.grams(rig.fw.average())


# -- boot, tare, the line ---------------------------------------------------

def test_boot_tares_then_streams_with_the_line_ok():
    rig = Rig(boot=False)
    rig.fw.on_boot()
    assert rig.touched                          # before the first tare: never blind
    rig.run(300)
    assert rig.touched and rig.fw.job_name == 'tare'
    rig.run(1200)
    assert rig.logs('tare') and not rig.touched
    t = rig.now
    rig.run(1000)
    got = rig.samples(t)
    assert 22 <= len(got) <= 28                 # 25 Hz
    assert all(s[2] & SUM_OK and s[2] & CAL and not s[2] & RAIL for s in got)
    assert abs(got[-1][3]) < 0.5


def test_line_follows_the_force_with_hysteresis():
    rig = Rig()
    for g, touched in ((4.0, False), (5.5, True), (4.0, True), (3.0, False), (-50, False)):
        rig.adc.grams = g
        rig.run(40)
        assert rig.touched == touched, g


def test_the_irq_keeps_the_line_while_the_main_loop_is_held():
    # USB prints and GC hold the loop 3-25 ms; an I2C timeout to the PN532 250 ms
    rig = Rig()
    rig.adc.grams = 10
    rig.stall(30)
    assert rig.touched
    rig.adc.grams = 0
    rig.stall(30)
    assert not rig.touched


def test_a_long_hold_overruns_the_ring_and_carries_on():
    rig = Rig()
    rig.stall(400)                              # 240 samples, the ring keeps 128
    rig.run(50)
    assert rig.fw._overruns > 100
    assert not rig.fw._fault and not rig.touched
    assert rig.arm() is True


def test_negative_force_trips_only_when_asked():
    # Z descents drift to -35 g before the contact (2026-11-19 logs): + only by default.
    # PROBE_XY's side contact can read - (a hand push read -72 g): threshold(g, release, neg)
    rig = Rig()
    rig.adc.grams = -40
    rig.run(40)
    assert not rig.touched
    rig.adc.grams = 0
    rig.cmd('threshold(2,1.4,2)', 20)
    assert rig.logs('threshold')[-1] == '2.00 g, release 1.40 g, negative 2.00 g'
    rig.adc.grams = -3
    rig.run(40)
    assert rig.touched
    rig.adc.grams = 0
    rig.run(40)
    assert not rig.touched
    rig.cmd('threshold(5,3.5)', 20)             # put back: the node's (+ only)
    rig.adc.grams = -40
    rig.run(40)
    assert not rig.touched


@pytest.mark.parametrize('args', ['0', '5,6', '5,0', '5,3,-1'])
def test_threshold_refuses_nonsense(args):
    rig = Rig()
    rig.cmd(f'threshold({args})', 10)
    assert rig.logs('threshold')[-1].startswith('refused')
    assert (rig.fw.threshold_g, rig.fw.release_g) == (5.0, 3.5)


# -- rails (2026-11-19) -----------------------------------------------------

def test_a_rail_in_travel_holds_the_line_and_stays_out_of_the_average():
    # fast moves: full scale for 0.05-1 s (-7570 g), the open input of a wire
    rig = Rig()
    rig.cmd('arm(lit)', 400)
    before = grams(rig)
    t = rig.now
    rig.adc.rail = -1
    rig.run(300)
    assert rig.touched
    assert rig.last()[2] & RAIL and not rig.last()[2] & TOUCH or rig.last()[2] & RAIL
    assert abs(grams(rig) - before) < 0.5       # the average kept its last good value
    rig.adc.rail = 0
    rig.run(60)
    assert not rig.touched and not rig.last()[2] & RAIL
    assert abs(rig.last()[3]) < 0.5
    line = rig.logs('rail', t)
    assert len(line) == 1 and line[0].startswith('- 3') and ' samples, raw -8388608..' in line[0]
    assert not rig.fw._fault


def test_a_plus_rail_is_one_too():
    rig = Rig()
    t = rig.now
    rig.adc.rail = 1
    rig.run(100)
    assert rig.touched and rig.last()[2] & RAIL
    rig.adc.rail = 0
    rig.run(60)
    assert not rig.touched and rig.logs('rail', t)[0].startswith('+ ')


def test_the_rail_flag_reaches_the_host_at_once():
    rig = Rig()
    t = rig.now
    rig.adc.rail = -1
    rig.run(10)                                 # well inside a 40 ms stream tick
    assert any(s[2] & RAIL for s in rig.samples(t))


def test_arm_in_a_rail_waits_for_a_clean_tare():
    # 14:4x: the arm at the prime spot caught ~5% railed samples -> +361 g after, the crash watch
    rig = Rig()
    rig.adc.rail = -1
    rig.cmd('arm(lit)', 150)
    rig.adc.rail = 0
    t = rig.now
    rig.run(800)
    assert rig.replies('armed')[-1]['armed'] is True
    assert abs(grams(rig)) < 0.5 and not rig.touched
    assert all(abs(s[3]) < 1 for s in rig.samples(t) if not s[2] & TARING)


def test_a_few_railed_samples_in_the_tare_window_do_not_move_the_zero():
    rig = Rig()
    rig.cmd('arm(lit)', 100)                    # the window is open (240 ms)
    rig.adc.glitches = [-FULL - 1] * 12         # 20 ms of rail
    rig.run(700)
    assert rig.replies('armed')[-1]['armed'] is True
    assert abs(grams(rig)) < 0.5


def test_arm_gives_up_in_a_rail_that_lasts_and_keeps_the_old_tare():
    rig = Rig()
    tare = rig.fw.CELL.tare_q
    rig.adc.rail = -1
    t = rig.now
    rig.cmd('arm(lit)', 2600)
    assert rig.replies('armed', t) == [{'hop': 0, 'role': 'lit', 'armed': False}]
    assert rig.fw.CELL.tare_q == tare
    assert 'railed samples' in rig.logs('tare', t)[-1]
    assert rig.touched


def test_tare_in_a_rail_fails_and_keeps_the_old_tare():
    # 15:00: a tare inside a rail read +7539 g on every sample until LIT restarted
    rig = Rig()
    tare = rig.fw.CELL.tare_q
    rig.adc.rail = -1
    t = rig.now
    rig.cmd('tare()', 3000)
    assert rig.logs('tare', t)[-1].startswith('failed')
    assert rig.fw.CELL.tare_q == tare
    rig.adc.rail = 0
    rig.run(100)
    assert abs(rig.last()[3]) < 0.5


def test_a_rail_that_lasts_is_a_fault_and_clears_when_it_ends():
    rig = Rig()
    t = rig.now
    rig.adc.rail = -1
    rig.run(2100)
    assert rig.fw._fault == 'railed' and rig.touched
    assert not rig.last()[2] & SUM_OK and rig.last()[2] & RAIL
    assert any('railed for' in s for s in rig.logs('adc', t))
    rig.run(1500)                               # set up again every RETRY_MS meanwhile
    assert rig.logs('adc', t).count('ok') >= 1
    rig.adc.rail = 0
    rig.run(200)
    assert not rig.fw._fault and not rig.touched
    assert rig.last()[2] & SUM_OK and abs(rig.last()[3]) < 0.5


def test_no_drift_tracking_through_a_rail():
    rig = Rig()
    tare = rig.fw.CELL.tare_q
    rig.adc.rail = 1
    rig.run(500)
    rig.adc.rail = 0
    rig.run(50)
    assert abs((rig.fw.CELL.tare_q - tare) >> 8) < 200


def test_a_single_glitch_neither_trips_nor_flags():
    # one wild sample (a bad SPI read): out of the average, the line unmoved, logged as a jump
    rig = Rig()
    rig.cmd('arm(lit)', 400)
    t = rig.now
    rig.adc.glitches = [350000 - 4000 * 1000]   # -4 kg in one sample: no force does that
    rig.run(60)
    assert not any(v == 0 for ms, v in rig.line_log if ms >= t)
    assert not any(s[2] & (RAIL | TOUCH) for s in rig.samples(t))
    line = rig.logs('rail', t)[0]
    assert line.startswith('jump ') and ', 1 samples, raw -3650000..-3650000' in line
    assert abs(grams(rig)) < 0.5


def test_a_flapping_wire_never_gets_a_partial_reading_through():
    # 2026-11-19 21:xx: after 24 railed samples one partial (-5360 g) passed as real, no RAIL
    # flag: the |g| crash watch shut down. Rails come with partial readings between them
    rig = Rig()
    rig.cmd('arm(lit)', 400)
    t = rig.now
    flap = []
    for i in range(30):
        flap += [-FULL - 1] * 25 + [350000 + 5360 * 1000 - i * 40000] + [-FULL - 1] * 3 + [350000 - 900000 + i * 1000]
    rig.adc.glitches = flap
    rig.run(len(flap) * 1000 // 600 + 5)
    rig.run(100)
    got = rig.samples(t)
    assert all(abs(s[3]) < 2 for s in got if not s[2] & RAIL), [s for s in got if abs(s[3]) >= 2][:3]
    assert not rig.touched and abs(rig.last()[3]) < 1


def test_an_open_input_reading_zero_is_a_rail_too():
    # 2026-11-19 23:17: an 846 ms rail, raw -1..8388607: the open input sat at 0 counts, steady, so it
    # settled and read as -161 g: the |g| crash watch shut down. This cell's zero is ~350000 counts
    rig = Rig()
    rig.cmd('arm(lit)', 400)
    t = rig.now
    flap = []
    for i in range(10):
        flap += [-FULL - 1] * 20 + [(-1, 0)[i % 2]] * 40 + [FULL] * 5
    rig.adc.glitches = flap
    rig.run(len(flap) * 1000 // 600 + 5)
    rig.run(100)
    got = rig.samples(t)
    assert all(abs(s[3]) < 2 for s in got if not s[2] & RAIL), [s for s in got if abs(s[3]) >= 2][:3]
    assert not rig.touched and abs(rig.last()[3]) < 1


def test_a_cell_whose_zero_is_near_zero_counts_reads_normally():
    rig = Rig(boot=False)
    rig.adc.zero = 200
    rig.fw.on_boot()
    rig.run(1500)
    rig.adc.grams = 3
    rig.run(100)
    assert not rig.last()[2] & RAIL and abs(rig.last()[3] - 3) < 0.5


def test_a_reading_no_force_can_give_is_a_rail():
    # 2026-11-20 00:25: an open input settled mid-range, -3753 g, in the air at Z8: the crash watch shut down
    rig = Rig()
    t = rig.now
    rig.adc.glitches = [-FULL - 1] * 30 + [350000 + 3753 * 1000] * 60 + [350000] * 40
    rig.run(250)
    got = rig.samples(t)
    assert all(abs(s[3]) < 2 for s in got if not s[2] & RAIL), [s for s in got if abs(s[3]) >= 2][:3]
    rig.adc.grams = 800             # a hard push, still a force: taken
    rig.run(100)
    assert not rig.last()[2] & RAIL and abs(rig.last()[3] - 800) < 5


def test_a_real_step_is_taken_after_a_short_hold():
    # a hard hit: hundreds of grams within a sample. Held touched, then believed
    rig = Rig()
    rig.adc.grams = 800
    rig.run(10)
    assert rig.touched
    rig.run(60)
    assert rig.touched and abs(grams(rig) - 800) < 2
    assert not rig.last()[2] & RAIL and rig.last()[3] > 700     # the crash watch sees it


def test_one_sample_spikes_are_glitches():
    # 2026-11-28 on the plotter: +/-120 g one-sample pairs as Z starts moving, under the old 500 g jump
    # limit: in the average (-9.9 g) they tripped probes in the air
    rig = Rig()
    rig.run(100)
    for spike in (120, -120):
        rig.adc.grams = spike
        rig.run(1.7)
    rig.adc.grams = 0
    for _ in range(12):
        rig.run(1.7)
        assert not rig.touched and abs(grams(rig)) < 1


def test_fast_real_forces_are_not_jumps():
    # a pen pressed at 25 mm/s into the bed: ~250 g/mm, ~10 g a sample
    rig = Rig()
    t = rig.now
    for i in range(60):
        rig.adc.grams = 10 * i
        rig.run(1.7)
    assert not [r for r in rig.logs('rail', t) if not r.startswith('0 ')]     # 350 g crosses 0 counts: a sample
    assert rig.touched and 520 < grams(rig) < 590    # the 12 sample average trails a ramp ~6 samples


# -- the ADC itself ---------------------------------------------------------

def test_a_stalled_adc_is_a_fault_until_it_delivers_again():
    rig = Rig()
    t = rig.now
    rig.adc.stopped = True
    rig.run(250)
    assert rig.fw._fault == 'no samples' and rig.touched
    assert not rig.last()[2] & SUM_OK
    rig.adc.stopped = False
    rig.run(100)
    assert not rig.fw._fault and not rig.touched
    assert 'samples again' in rig.logs('adc', t)


def test_an_adc_that_stays_stalled_is_set_up_again():
    rig = Rig()
    t = rig.now
    rig.adc.stopped = True
    rig.run(3500)
    assert rig.adc.regs == [0, 0, 0, 0] or rig.fw._setup_at > t   # RESET + setup, every RETRY_MS
    rig.adc.stopped = False
    rig.run(3500)
    assert not rig.fw._fault and not rig.touched


def test_registers_that_change_are_caught_and_set_again():
    # a glitch on SPI or a brown-out leaves the chip running at another gain or input
    rig = Rig()
    t = rig.now
    rig.adc.poke(0, 0x00)                       # gain 1
    rig.run(1100)
    assert rig.fw._fault == 'registers changed' and rig.touched
    rig.run(3500)
    assert not rig.fw._fault and rig.adc.regs == list(rig.fw.adc.config())
    assert not rig.touched


def test_a_missing_adc_is_a_fault_and_tried_again():
    rig = Rig(boot=False)
    rig.adc.missing = True
    rig.fw.on_boot()
    rig.run(500)
    assert rig.fw._fault.startswith('reset state') and rig.touched
    rig.adc.missing = False
    rig.run(3500)
    assert not rig.fw._fault
    rig.run(1000)
    assert not rig.touched and rig.fw.CELL.tare_q is not None


def test_the_register_check_never_reads_inside_the_irq():
    rig = Rig()
    calls = []
    read_regs = rig.fw.adc.read_regs

    def checked(*a):
        calls.append(rig.irq_off)
        return read_regs(*a)
    rig.fw.adc.read_regs = checked
    rig.run(2100)
    assert calls and all(c > 0 for c in calls)


# -- jobs -------------------------------------------------------------------

def test_arm_stops_the_noise_check():
    # PROBE_XY read the threshold with diag(), whose 2 s noise job held the arm off: no reply
    rig = Rig()
    rig.cmd('diag()', 50)
    assert rig.fw.job_name == 'noise'
    assert rig.arm() is True
    assert 'noise check stopped by arm' in rig.logs('diag')


def test_arm_during_a_tare_answers_at_once():
    rig = Rig()
    t = rig.now
    rig.cmd('tare()', 20)
    rig.cmd('arm(lit)', 20)
    assert rig.replies('armed', t) == [{'hop': 0, 'role': 'lit', 'armed': False}]


def test_a_second_arm_while_arming_gives_one_reply():
    rig = Rig()
    t = rig.now
    rig.cmd('arm(lit)', 50)
    rig.cmd('arm(lit)', 600)
    assert rig.replies('armed', t) == [{'hop': 0, 'role': 'lit', 'armed': True}]


def test_the_line_holds_touched_while_taring():
    rig = Rig()
    rig.cmd('arm(lit)', 100)
    assert rig.touched and rig.last()[2] & TARING
    rig.run(300)
    assert not rig.touched and rig.last()[2] & ARMED


def test_calibrate_with_railed_samples_fails():
    rig = Rig()
    k = rig.fw.CELL.k
    rig.adc.grams = 100
    rig.adc.rail = -1
    rig.cmd('calibrate(100)', 1700)
    assert 'railed samples' in rig.logs('calibrate')[-1]
    assert rig.fw.CELL.k == k


def test_calibrate():
    rig = Rig()
    rig.adc.grams = 100
    rig.cmd('calibrate(100)', 1700)
    assert rig.logs('calibrate')[-1].startswith('100')
    assert abs(rig.fw.CELL.k - 1000) < 5


def test_drift_is_tracked_only_untouched_and_unarmed():
    rig = Rig()
    rig.adc.drift = 1000                        # 1 g of drift (a step over release/2 is no drift)
    rig.run(20000)
    assert abs(grams(rig)) < 0.3
    rig.cmd('arm(lit)', 400)
    rig.adc.drift = 2000
    rig.run(5000)
    assert abs(grams(rig) + 1) < 0.3            # armed: the zero stays put


# -- the main loop ----------------------------------------------------------

def test_an_error_in_a_pass_holds_the_line_until_one_goes_through():
    rig = Rig()
    broken = [True]
    check_bed = rig.fw.check_bed

    def flaky():
        if broken[0]:
            raise ValueError('boom')
        check_bed()
    rig.fw.check_bed = flaky
    rig.fw.turn()
    assert rig.touched and rig.logs('error')
    broken[0] = False
    rig.run(30)
    assert not rig.touched


def test_twenty_errors_in_a_row_give_up_to_the_rescue_loop():
    rig = Rig()
    rig.fw.check_bed = lambda: 1 / 0
    with pytest.raises(ZeroDivisionError):
        rig.run(100)


def test_the_watchdog_is_fed_through_a_stall_command():
    rig = Rig()
    rig.cmd('stall(6000)')
    rig.fw.turn()
    rig.run(10)


def test_the_ticks_wrap_changes_nothing():
    # MicroPython's ticks_ms wraps at 2^30 (12.4 days)
    rig = Rig(start_ms=(1 << 30) - 3000)
    rig.run(6000)
    assert not rig.fw._fault and rig.now < 10000
    assert rig.arm() is True
    rig.adc.grams = 10
    rig.run(40)
    assert rig.touched


def test_the_sample_counter_wraps():
    rig = Rig()
    rig.fw._iv[0] = rig.fw._read = rig.fw.WRAP - 50
    rig.run(500)
    assert rig.fw._iv[0] < 1000 and rig.fw._overruns == 0
    assert rig.arm() is True


# -- tunes on LIT's clock (2026-11-19) --------------------------------------

def buzzes(rig, addr=0x1e):
    return [(ms, int.from_bytes(b[:4], 'little'), int.from_bytes(b[4:], 'little'))
            for ms, b in rig.devices[addr].writes]


def test_tune_notes_are_written_on_time():
    rig = Rig()
    t = rig.now
    rig.cmd('tune(30,100,2637:160:0,2093:250:271)', 600)
    got = buzzes(rig, 30)
    assert [hz for _, hz, _ in got] == [2637, 2093]
    assert abs(got[0][2] - 160) <= 2 and abs(got[1][2] - 250) <= 2     # a late ms comes off the note
    assert abs(got[0][0] - t - 100) <= 2 and abs(got[1][0] - got[0][0] - 271) <= 2
    assert rig.logs('tune')[-1].startswith('played 2, dropped 0, late ')


def test_a_late_note_is_shortened_and_one_too_late_dropped():
    rig = Rig()
    rig.cmd('tune(30,0,1000:100:0,1000:30:40,1000:100:200)')
    rig.fw.turn()
    rig.stall(70)                               # the loop held: note 2 has 0 ms left
    rig.run(300)
    got = buzzes(rig, 30)
    assert len(got) == 2 and got[1][2] == 100
    assert rig.logs('tune')[-1].startswith('played 2, dropped 1')


def test_a_tune_while_arming_leaves_the_tare_clean():
    # the buzzer issue: a tune plays on the Qwiic bus while the cell tares on SPI
    rig = Rig()
    notes = ','.join(f'{2000 + 100 * i}:30:{40 * i}' for i in range(12))
    rig.cmd(f'tune(30,0,{notes})')
    rig.cmd('arm(lit)', 600)
    assert rig.replies('armed')[-1]['armed'] is True
    assert abs(grams(rig)) < 0.5 and len(buzzes(rig, 30)) == 12


def test_a_buzzer_that_fails_drops_its_notes_and_frees_the_bus():
    rig = Rig()
    rig.devices[0x1e] = Device(fail='timeout', hold=True)
    rig.cmd('tune(30,0,1000:100:0,1000:100:150)', 400)
    assert rig.logs('tune')[-1].startswith('played 0, dropped 2')
    assert not rig.bus_held and rig.fw.qwiic is not None


def test_tune_queue_is_capped():
    rig = Rig()
    notes = ','.join(f'1000:20:{i}' for i in range(300))
    rig.cmd(f'tune(30,1000,{notes})', 10)
    assert len(rig.fw._notes) == rig.fw.TUNE_MAX


# -- the Qwiic port ---------------------------------------------------------

def test_i2c_transfer_replies_and_uses_its_own_timeout():
    rig = Rig()
    rig.cmd('i2c(7,36,t250000,w4a,r2)', 10)
    assert rig.replies('i2c')[-1] == {'id': '7', 'ok': True, 'data': ['0101']}
    assert rig.i2c_opens[-1] == 250000


def test_i2c_timeout_recovers_the_bus():
    # 2026-11-08: the PN532 kept SDA low after a timeout, every transaction after it timed out
    rig = Rig()
    rig.devices[0x24] = Device(fail='timeout', hold=True)
    rig.cmd('i2c(8,36,r1)', 50)
    assert rig.replies('i2c')[-1]['ok'] is False and 'OSError(110' in rig.replies('i2c')[-1]['error']
    assert not rig.bus_held
    rig.cmd('i2c(9,32,r1)', 50)
    assert rig.replies('i2c')[-1]['ok'] is True


def test_scan_refuses_a_held_bus_without_biting_the_watchdog():
    rig = Rig()
    rig.bus_held = rig.bus_stuck = True
    rig.cmd('i2c_scan(s)', 50)
    reply = rig.replies('i2c')[-1]
    assert reply['ok'] is False and reply['error'] == 'the bus is held low'


def test_the_cell_keeps_going_through_a_long_i2c_timeout():
    rig = Rig()
    rig.devices[0x24] = Device(fail='timeout')
    rig.adc.grams = 10
    rig.cmd('i2c(10,36,t250000,r1)')
    rig.fw.turn()                               # 250 ms inside one pass
    assert rig.touched
    rig.adc.grams = 0
    rig.run(50)
    assert not rig.touched and not rig.fw._fault


# -- the bed dock -----------------------------------------------------------

def test_a_bed_is_powered_after_a_second_and_cut_when_removed():
    rig = Rig()
    rig.analog[rig.node['bed_detect']] = 45115          # BED_5
    rig.run(500)
    assert not rig.fw.bed_power
    rig.run(700)
    assert rig.fw.bed_power and rig.fw.placed == 1
    rig.analog[rig.node['bed_detect']] = 65535
    rig.run(300)
    assert not rig.fw.bed_power and rig.fw.placed == 2


def test_flip_turns_the_sign_and_keeps_it():
    rig = Rig()
    rig.cmd('flip()', 10)
    assert rig.fw.CELL.sign == 1 and rig.logs('flip')[-1] == 'sign 1'
    rig.adc.grams = -10
    rig.run(40)
    assert rig.touched
    rig2 = Rig(boot=False)
    rig2.fw.CAL_FILE = rig.fw.CAL_FILE
    rig2.fw.load_cal()
    assert rig2.fw.CELL.sign == 1


# -- trip modes and raw samples (the knife, 2026-11-20) ----------------------

def ramp(rig, g0, g1, ms, step_ms=10):
    '''The force from g0 to g1 over ms, in steps.'''
    n = max(1, ms // step_ms)
    for i in range(1, n + 1):
        rig.adc.grams = g0 + (g1 - g0) * i / n
        rig.run(step_ms)


def test_band_trips_over_hi_and_under_lo_only_once_lo_was_reached():
    rig = Rig()
    rig.cmd('trip(band,6,25)', 20)
    assert rig.logs('trip')[-1] == 'band 6.00..25.00 g'
    rig.adc.grams = 5.5                         # over the plain 5 g threshold, under lo: not reached yet
    rig.run(60)
    assert not rig.touched
    ramp(rig, 5.5, 20, 200)
    assert not rig.touched
    ramp(rig, 20, 4, 200)                       # rode out: under lo after reaching it
    assert rig.touched
    assert rig.last()[2] & 0x80                 # LOAD_TRIP
    rig.adc.grams = 12
    rig.run(60)
    assert rig.touched                          # latched
    rig.cmd('trip(off)', 30)
    assert rig.touched and not rig.last()[2] & 0x80     # off: the 5 g threshold's rule, 12 g is over it
    rig.adc.grams = 1
    rig.run(60)
    assert not rig.touched
    rig.cmd('trip(band,0,25)', 20)              # lo 0: no low side
    rig.adc.grams = 0
    rig.run(60)
    assert not rig.touched
    rig.adc.grams = 26
    rig.run(60)
    assert rig.touched


def test_band_sustain_rides_out_a_knock_but_not_a_push():
    rig = Rig()
    rig.cmd('trip(band,0,6)', 20)
    rig.adc.grams = 20                          # a 10 ms knock (2026-11-22: a holder rang +-20 g)
    rig.run(10)
    rig.adc.grams = 0
    rig.run(60)
    assert rig.touched                          # no sustain: the knock trips
    rig.cmd('trip(band,0,6,30)', 20)
    assert rig.logs('trip')[-1] == 'band 0.00..6.00 g, sustain 30 ms, ramp 0.00 g/s'
    assert not rig.touched
    rig.adc.grams = 20
    rig.run(10)
    rig.adc.grams = 0
    rig.run(60)
    assert not rig.touched                      # 30 ms: the knock rides through
    rig.adc.grams = 8                           # a push that stays
    rig.run(30)
    assert not rig.touched
    rig.run(40)
    assert rig.touched


def test_band_ramp_follows_a_slow_drift_and_trips_on_contact():
    rig = Rig()
    rig.cmd('trip(band,0,6,0,3)', 20)           # hi rises 3 g/s: a descent's cable drift
    ramp(rig, 0, 10, 4000)                      # 2.5 g/s for 4 s: under hi + 12 g
    assert not rig.touched
    ramp(rig, 10, 20, 100)                      # contact: +10 g in 0.1 s
    assert rig.touched
    rig.adc.grams = 0
    rig.run(60)
    rig.cmd('trip(band,0,6)', 20)               # a new band: the ramp starts from 0 again
    rig.run(60)
    assert not rig.touched
    ramp(rig, 0, 10, 4000)
    assert rig.touched                          # no ramp: the drift trips at 6 g


def test_pierce_trips_on_a_plateau_or_a_drop_from_min_on_and_over_max():
    rig = Rig()
    rig.cmd('trip(pierce,5,1.5,300,0.5,60)', 20)
    assert rig.logs('trip')[-1] == 'pierce from 5.00 g, drop 1.50 g, flat 300 ms, rise 0.50 g, max 60.00 g'
    rig.adc.grams = 3
    rig.run(500)                                # flat under min: nothing
    assert not rig.touched
    ramp(rig, 3, 12, 1000)                      # 9 g/s: a rise of 0.5 every ~55 ms
    assert not rig.touched
    rig.adc.grams = 12                          # the plateau: through
    rig.run(250)
    assert not rig.touched
    rig.run(120)
    assert rig.touched
    rig.cmd('trip(off)', 20)
    rig.cmd('trip(pierce,5,1.5,0)', 20)         # no plateau trip: a drop only
    rig.adc.grams = 12
    rig.run(1000)
    assert not rig.touched
    ramp(rig, 12, 10, 100)
    assert rig.touched
    rig.cmd('trip(pierce,5,1.5,0,0.5,30)', 20)
    ramp(rig, 10, 31, 300)                      # over max
    assert rig.touched


def test_an_arm_puts_the_threshold_back():
    rig = Rig()
    rig.cmd('trip(band,0,50)', 20)
    rig.adc.grams = 10
    rig.run(60)
    assert not rig.touched                      # 10 g under hi
    rig.adc.grams = 0
    assert rig.arm() is True
    assert rig.logs('trip')[-1] == 'off (arm)'
    rig.adc.grams = 10
    rig.run(60)
    assert rig.touched                          # the 5 g threshold again


@pytest.mark.parametrize('args', ['band,5', 'band,25,6', 'band,-1,5', 'band,0,6,-1', 'band,0,6,0,-1',
                                  'band,0,6,0,2000', 'band,0,6,0,1,1', 'pierce,0,1,100', 'pierce,5,0,100',
                                  'pierce,5,1,-1', 'pierce,5,1,100,0.5,4', 'what', 'band,a,b', 'off,1'])
def test_trip_refuses_nonsense(args):
    rig = Rig()
    rig.cmd(f'trip({args})', 10)
    assert rig.logs('trip')[-1].startswith('refused')
    assert rig.fw._iv[20] == 0


def test_raw_sends_each_sample_with_its_number():
    rig = Rig()
    rig.cmd('rate(100)', 10)
    rig.cmd('raw(on)', 20)
    rig.adc.grams = 7.0
    t = rig.now
    rig.run(300)
    feet = [rig.link.unpack_data(p)[2][3] for tt, kind, p in rig.frames if kind == rig.link.T_DATA and tt >= t]
    pairs = [q for f in feet for q in f]
    n = [q[1] for q in pairs]
    assert len(pairs) >= 150                    # 600/s for 0.3 s, most of them
    assert all(b == a + 1 for a, b in zip(n, n[1:]) if b > a)      # consecutive, oldest first
    assert abs(pairs[-1][0] / 1000.0 - 7.0) < 1.5                  # one sample: noisier than the mean
    rig.cmd('raw(off)', 30)
    t = rig.now
    rig.run(100)
    assert all(not rig.link.unpack_data(p)[2][3] for tt, kind, p in rig.frames if kind == rig.link.T_DATA and tt >= t)
