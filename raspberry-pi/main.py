#!/usr/bin/env python3
# TPJ Reflex System 

import time, random, json, threading, atexit, socket, datetime
import os
import tm1637
import RPi.GPIO as GPIO
import board, busio
from adafruit_neotrellis.neotrellis import NeoTrellis
from adafruit_ssd1306 import SSD1306_I2C
from PIL import Image, ImageDraw, ImageFont
from smbus2 import SMBus
from fpdf import FPDF



perf_data = {
    "distance": [],    
    "time": [],         
    "hits": [],         
    "misses": []        
}

start_time = time.time()   


def perf_server():
 
    s = socket.socket()
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    s.bind(("0.0.0.0", 5006))
    s.listen(1)
    print("[LIVE PERF SERVER] Running on port 5006")

    while True:
        conn, addr = s.accept()
        try:
            conn.send(json.dumps(perf_data).encode())
        except Exception as e:
            print("[LIVE PERF SERVER ERROR]", e)
        finally:
            conn.close()


threading.Thread(target=perf_server, daemon=True).start()



# ===================== GLOBAL SETTINGS =====================
MUTE = False
TOTAL_SECONDS = 90
TEST_WAVES = 6

SEGMENT_ACTIVE = True     # IoT-Controlled Output
_display_state = "ON"
BASELINE_SCORE = 100.0
PASS_THRESH    = 140.0

# ===================== PIN DEFINITIONS (BCM) =====================
BUZZER = 24
TRIG, ECHO = 21, 20
JOY_SW = 22

I2C_BUS_ID = 0
ADS7830_ADDR = 0x4B
JOY_CH_X, JOY_CH_Y = 6, 7

ROW_PINS = [5, 6, 13, 19]
COL_PINS = [26, 16, 25]

TM1637_CLK = 23
TM1637_DIO = 18

GPIO.setwarnings(False)
GPIO.setmode(GPIO.BCM)


# ===================== OLED =====================
i2c = busio.I2C(board.SCL, board.SDA)
oled = SSD1306_I2C(128, 64, i2c, addr=0x3C)

try:
    FONT = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 10)
except:
    FONT = ImageFont.load_default()

def oled_text(lines):
    oled.fill(0)
    img = Image.new("1", (128,64))
    draw = ImageDraw.Draw(img)
    y = 2
    for line in lines[:5]:
        draw.text((2, y), line.encode("ascii","ignore").decode(), 255, font=FONT)
        y += 12
    oled.image(img)
    oled.show()

def oled_status(a, b):
    oled_text([a, b])

# ===================== ULTRASONIC =====================
GPIO.setup(TRIG, GPIO.OUT)
GPIO.setup(ECHO, GPIO.IN)

def read_distance(timeout=0.03):
    GPIO.output(TRIG, False)
    time.sleep(0.0002)
    GPIO.output(TRIG, True)
    time.sleep(0.00001)
    GPIO.output(TRIG, False)

    t0 = time.time()
    while GPIO.input(ECHO) == 0:
        if time.time() - t0 > timeout: return -1
    t1 = time.time()

    while GPIO.input(ECHO) == 1:
        if time.time() - t1 > timeout: return -1
    t2 = time.time()

    return round((t2 - t1) * 17150, 1)

# ===================== TM1637 DISPLAY =====================

# Display driver
tm = tm1637.TM1637(clk=TM1637_CLK, dio=TM1637_DIO)

# Brightness (0–7)
tm.brightness = 3


SEGMENT_ACTIVE = True

def tm_show(text="0000"):
   
    if SEGMENT_ACTIVE:
        tm.show(text)

def tm_show_SB():
    
    tm_show("SB  ")

# ===================== COUNTDOWN TIMER =====================
_timer_stop = threading.Event()
_end_ts = None

def time_left_seconds():
    if _end_ts is None: return 0
    return max(0, int(round(_end_ts - time.monotonic())))

def start_test_timer():
    global _end_ts
    if not SEGMENT_ACTIVE:
        return
    _end_ts = time.monotonic() + TOTAL_SECONDS
    _timer_stop.clear()

    def loop():
        prev = ""
        while not _timer_stop.is_set():
            left = time_left_seconds()
            disp = f"{left//60:02d}{left%60:02d}"
            if disp != prev:
                tm_show(disp)
                prev = disp
            if left <= 0:
                break
            time.sleep(0.2)
        tm_show("0000")

    threading.Thread(target=loop, daemon=True).start()

def stop_test_timer():
    _timer_stop.set()
    time.sleep(0.05)
    tm.show("    ")

# ===================== KEYPAD =====================
for r in ROW_PINS:
    GPIO.setup(r, GPIO.OUT)
    GPIO.output(r, 1)

for c in COL_PINS:
    GPIO.setup(c, GPIO.IN, pull_up_down=GPIO.PUD_UP)

KEYPAD = [
    ['1','2','3'],
    ['4','5','6'],
    ['7','8','9'],
    ['*','0','#']
]

_last_key_time = 0
def keypad_read():
    global _last_key_time
    if time.time() < _last_key_time:
        return None

    for ri, rpin in enumerate(ROW_PINS):
        GPIO.output(rpin, 0)
        time.sleep(0.003)
        for ci, cpin in enumerate(COL_PINS):
            stable = True
            for _ in range(3):
                if GPIO.input(cpin) != 0:
                    stable = False
                    break
                time.sleep(0.002)
            if stable:
                ch = KEYPAD[ri][ci]
                while GPIO.input(cpin) == 0:
                    time.sleep(0.005)
                GPIO.output(rpin, 1)
                _last_key_time = time.time() + 0.12
                return ch
        GPIO.output(rpin, 1)
    return None

# ===================== JOYSTICK (ADS7830) =====================
bus0 = SMBus(I2C_BUS_ID)
CMD = (0x84,0xC4,0x94,0xD4,0xA4,0xE4,0xB4,0xF4)

GPIO.setup(JOY_SW, GPIO.IN, pull_up_down=GPIO.PUD_UP)

def ads7830_read(ch):
    bus0.write_byte(ADS7830_ADDR, CMD[ch&7])
    return bus0.read_byte(ADS7830_ADDR)

def median(ch, n=5):
    vals = [ads7830_read(ch) for _ in range(n)]
    vals.sort()
    return vals[n//2]

class joy: pass

def init_joy():
    joy.cx = median(JOY_CH_X, 9)
    joy.cy = median(JOY_CH_Y, 9)
    joy.xf = joy.yf = 0.0
    joy.alpha = 0.35
    joy.enter = 0.35
    joy.exit = 0.25
    joy.last = None

init_joy()

def _norm(v, mid, dead=6, span=128):
    dv = v - mid
    if abs(dv) <= dead:
        return 0.0
    x = dv / span
    return max(-1.0, min(1.0, x))

def joystick_step():
    xr = median(JOY_CH_X)
    yr = median(JOY_CH_Y)
    sel = (GPIO.input(JOY_SW) == 0)

    joy.xf = joy.alpha*joy.xf + (1-joy.alpha)*_norm(xr, joy.cx)
    joy.yf = joy.alpha*joy.yf + (1-joy.alpha)*_norm(yr, joy.cy)

    d = None
    if joy.yf <= -joy.enter: d="UP"
    elif joy.yf >= joy.enter: d="DOWN"
    elif joy.xf <= -joy.enter: d="LEFT"
    elif joy.xf >= joy.enter: d="RIGHT"

    if d == joy.last:
        d = None
    if d: joy.last = d

    return d, sel

# ===================== NEOTRELLIS =====================
trellis = NeoTrellis(i2c, addr=0x2E)
OFF=(0,0,0)
RED=(255,0,0)
YEL=(255,120,0)
CYAN=(0,160,255)
MAG=(255,0,180)
GRN=(0,255,0)
BLU=(0,0,255)

for i in range(16):
    trellis.pixels[i] = OFF

last_press=None
press_rt_ms=None
press_start=0.0

def on_press(event):
    global last_press, press_rt_ms
    if press_rt_ms is None:
        last_press = event.number
        press_rt_ms = int((time.time()-press_start)*1000)

for k in range(16):
    trellis.activate_key(k, NeoTrellis.EDGE_RISING)
    trellis.callbacks[k] = on_press

# -------------------- QUESTIONNAIRE --------------------

def age_to_bin(age):
    if age < 18: return "<18"
    if 18 <= age <= 24: return "18-24"
    if 25 <= age <= 34: return "25-34"
    if 35 <= age <= 44: return "35-44"
    if 45 <= age <= 54: return "45-54"
    if 55 <= age <= 64: return "55-64"
    return "65+"

def read_age_from_keypad(min_age=1, max_age=120):
    digits = ""
    while True:
        show = digits if digits else "_"
        oled_text(["Q1: Enter age", f"Age: {show}", "", "*=Back #=OK"])
        ch = keypad_read()
        if ch is None:
            time.sleep(0.03)
            continue
        if ch == '#':
            if digits == "":
                continue
            val = int(digits)
            if not (min_age <= val <= max_age):
                oled_text(["Invalid age", f"{min_age}-{max_age} allowed"])
                time.sleep(0.8)
                digits = ""
                continue
            return val
        elif ch == '*':
            digits = digits[:-1]
        elif ch.isdigit():
            if len(digits) < 3:
                digits += ch

def choose_option_numeric(title, options):
    lines = []
    row = []
    for i, opt in enumerate(options, 1):
        row.append(f"{i} {opt}")
        if len(row) == 3:
            lines.append("  ".join(row))
            row = []
    if row: lines.append("  ".join(row))

    while True:
        oled_text([title] + lines[:3] + ["Press number"])
        ch = keypad_read()
        if ch and ch.isdigit():
            k = int(ch)
            if 1 <= k <= len(options):
                return options[k-1]

def run_questionnaire():
    answers = {}
    age_val = read_age_from_keypad()
    answers["age_group"] = age_to_bin(age_val)
    answers["sex"] = choose_option_numeric(
        "Q2 Sex at birth", ["Male","Female","Prefer not to say"]
    )
    answers["vision_glasses"] = choose_option_numeric(
        "Glasses/contacts?", ["Yes","No"]
    )
    answers["color_deficiency"] = choose_option_numeric(
        "Color difficulty?", ["Yes","No","Unsure"]
    )
    answers["sleep"] = choose_option_numeric(
        "Sleep last night", ["<5h","5-7h","7-9h",">9h"]
    )
    answers["caffeine"] = choose_option_numeric(
        "Caffeine 4h?", ["None","~1","2-3",">3"]
    )
    answers["meds"] = choose_option_numeric(
        "Meds affecting alertness?", ["None","Stimulant","Sedating","Other"]
    )
    answers["hand_strain"] = choose_option_numeric(
        "Hand strain 24h?", ["Yes","No"]
    )
    oled_text(["Questionnaire", "Saved"])
    time.sleep(0.7)
    return answers

# -------------------- DIFFICULTY SELECTION --------------------

DIFFICULTY_PRESETS = {
    "REHAB": {
        "seqs":[3,4,4,5,5,6],
        "flash":[600,580,560,540,520,500],
        "isi":[180,170,160,150,140,130],
        "surprise":[0.05,0.06,0.07,0.08,0.09,0.10],
        "mult":2.5,
        "base":0.8
    },
    "GENERAL":{
        "seqs":[4,5,6,7,8,9],
        "flash":[500,460,420,380,340,300],
        "isi":[140,120,110,100,90,80],
        "surprise":[0.10,0.12,0.14,0.16,0.18,0.20],
        "mult":2.0,
        "base":1.0
    },
    "SPORT":{
        "seqs":[5,6,7,8,9,10],
        "flash":[400,360,320,280,240,200],
        "isi":[100,90,80,70,60,50],
        "surprise":[0.15,0.18,0.20,0.22,0.25,0.28],
        "mult":1.5,
        "base":1.3
    }
}

def select_difficulty():
    global SEQS_PER_WAVE, FLASH_MS_WAVE, ISI_MS_WAVE
    global SURPRISE_P_WAVE, RECALL_TIME_MULT, DIFF_BASE

    oled_text([
        "Select Difficulty:",
        "1 Sport",
        "2 Rehab",
        "3 General",
        "Press number"
    ])

    preset = None
    level_name = ""

    while True:
        ch = keypad_read()
        if ch == '1':
            preset = DIFFICULTY_PRESETS["SPORT"]
            level_name = "SPORT"
            break
        elif ch == '2':
            preset = DIFFICULTY_PRESETS["REHAB"]
            level_name = "REHAB"
            break
        elif ch == '3':
            preset = DIFFICULTY_PRESETS["GENERAL"]
            level_name = "GENERAL"
            break
        time.sleep(0.03)

    SEQS_PER_WAVE   = preset["seqs"]
    FLASH_MS_WAVE   = preset["flash"]
    ISI_MS_WAVE     = preset["isi"]
    SURPRISE_P_WAVE = preset["surprise"]
    RECALL_TIME_MULT = preset["mult"]
    DIFF_BASE        = preset["base"]

    oled_text(["Difficulty:", level_name, "OK"])
    time.sleep(1.0)
    return level_name

# -------------------- SOBRIETY TEST --------------------

def sobriety_test():
    dirs=['UP','DOWN','LEFT','RIGHT']
    steps=[]
    pi_idx=random.randint(0,4)
    for i in range(5):
        if i == pi_idx:
            steps.append("PRESS")
        else:
            steps.append(random.choice(dirs))

    errors = 0
    for i, st in enumerate(steps, 1):
        msg = "Press joystick" if st == "PRESS" else f"Move joystick {st}"
        oled_status("Sobriety", f"{i}/5  {msg}")

        t0 = time.time()
        ok = False
        while time.time()-t0 < 3.0:
            d,sel = joystick_step()
            if st == "PRESS":
                if sel:
                    ok = True
                    break
                elif d: break
            else:
                if d == st:
                    ok = True
                    break
                elif sel or (d and d != st):
                    break
            time.sleep(0.02)

        if not ok:
            errors += 1
        if errors >= 3:
            return False
    return True

# -------------------- SCORING HELPERS --------------------

def reaction_mul(ms):
    if ms is None: return 0.8
    if ms <= 200: return 1.3
    if ms <= 350: return 1.15
    if ms <= 500: return 1.0
    if ms <= 700: return 0.9
    return 0.8

def distance_mul(cm):
    if cm <= 0: return 1.0
    if cm < 15: return 0.8
    if cm < 20: return 1.0
    if 20 <= cm <= 35: return 1.2
    if cm <= 45: return 1.0
    if cm <= 60: return 0.9
    return 0.85

def compute_required_time():
    total = 0.0

    for w in range(TEST_WAVES):
        seq_len = SEQS_PER_WAVE[w]
        flash_ms = FLASH_MS_WAVE[w]
        isi_ms = ISI_MS_WAVE[w]
        surprise_p = SURPRISE_P_WAVE[w]

        
        total += seq_len * ((flash_ms/1000.0) + (isi_ms/1000.0))

       
        total += (flash_ms/1000.0)

        
        total += seq_len * max(1.2, (flash_ms * RECALL_TIME_MULT)/1000.0)

    return int(total + 2)   
 



# -------------------- PLAY WAVES --------------------

def make_sequence(n):
    colors=[YEL,CYAN,MAG,GRN,BLU]
    seq=[]
    prev=None
    for i in range(n):
        k=random.randrange(0,16)
        while k == prev:
            k=random.randrange(0,16)
        seq.append((k, colors[i%len(colors)]))
        prev = k
    return seq


def play_waves():
    global last_press, press_rt_ms, press_start

    hits = 0
    misses = 0
    wrong = 0
    total = 0.0

    rt_list = []
    dist_list = []

    for w in range(TEST_WAVES):

        
        if SEGMENT_ACTIVE and time_left_seconds() <= 0:
            break

        seq_len = SEQS_PER_WAVE[w]
        flash_ms = FLASH_MS_WAVE[w]
        isi_ms = ISI_MS_WAVE[w]
        surprise_p = SURPRISE_P_WAVE[w]

        
        #   WAVE PLAYBACK PHASE
        
        oled_text([f"Wave {w+1}/{TEST_WAVES}", "Memorize!"])
        seq = make_sequence(seq_len)

        for k,color in seq:
            if SEGMENT_ACTIVE and time_left_seconds() <= 0:
                break

            trellis.pixels[k] = color
            time.sleep(flash_ms/1000.0)
            trellis.pixels[k] = OFF
            time.sleep(isi_ms/1000.0)

            
            #     SURPRISE TRIAL
            
            if random.random() < surprise_p:
                rk = random.randrange(0,16)
                trellis.pixels[rk] = RED

                last_press = None
                press_rt_ms = None
                press_start = time.time()
                t_dead = time.time() + (flash_ms/1000.0)

                while time.time() < t_dead:
                    trellis.sync()
                    if press_rt_ms is not None:

                        rt = press_rt_ms
                        cm = read_distance()

                        rt_list.append(rt)
                        dist_list.append(cm)

                        #  ADD TO LIVE DATA FOR GRAPH
                        perf_data["distance"].append(cm)
                        perf_data["time"].append(time.time() - start_time)
                        perf_data["hits"].append(hits)
                        perf_data["misses"].append(misses)

                        if last_press == rk:
                            total += 6.0 * DIFF_BASE * reaction_mul(rt) * distance_mul(cm)
                        else:
                            total -= 2.0
                            wrong += 1

                        break
                    time.sleep(0.003)

                trellis.pixels[rk] = OFF

        
        #   RECALL PHASE
        
        oled_text([f"Wave {w+1}/{TEST_WAVES}", "Repeat!"])

        for k,color in seq:

            if SEGMENT_ACTIVE and time_left_seconds() <= 0:
                break

            trellis.pixels[k] = color
            last_press = None
            press_rt_ms = None
            press_start = time.time()

            deadline = time.time() + max(1.2, (flash_ms*RECALL_TIME_MULT)/1000.0)
            got = False

            while time.time() < deadline:
                trellis.sync()
                if press_rt_ms is not None:

                    rt = press_rt_ms
                    cm = read_distance()

                    rt_list.append(rt)
                    dist_list.append(cm)

                    #  LIVE DATA
                    perf_data["distance"].append(cm)
                    perf_data["time"].append(time.time() - start_time)
                    perf_data["hits"].append(hits)
                    perf_data["misses"].append(misses)

                    if last_press == k:
                        hits += 1
                        total += 10.0 * DIFF_BASE * reaction_mul(rt) * distance_mul(cm)
                    else:
                        wrong += 1
                        total -= 3.0
                        try:
                            trellis.pixels[last_press] = RED
                            time.sleep(0.12)
                        except:
                            pass

                    got = True
                    break
                time.sleep(0.003)

            trellis.pixels[k] = OFF

            if not got:
                misses += 1
                total -= 1.5

                # LIVE DATA MISS LOG
                perf_data["distance"].append(-1)
                perf_data["time"].append(time.time() - start_time)
                perf_data["hits"].append(hits)
                perf_data["misses"].append(misses)

    return {
        "hits": hits,
        "misses": misses,
        "wrong": wrong,
        "score": round(total,1),
        "rt_list": rt_list,
        "dist_list": dist_list
    }

# -------------------- PDF EXPORT --------------------
def generate_pdf(result_data, questionnaire_data):
    pdf = FPDF()
    pdf.add_page()
    pdf.set_font("Arial", size=12)

    pdf.cell(200, 10, txt="TPJ Reflex Test Results", ln=True, align='C')
    pdf.ln(5)

    # Timestamp
    timestamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    pdf.set_font("Arial", size=11)
    pdf.cell(200, 8, txt=f"Timestamp: {timestamp}", ln=True)
    pdf.ln(5)

    # Questionnaire section
    pdf.set_font("Arial", size=12)
    pdf.cell(200, 8, txt="Questionnaire Responses:", ln=True)
    pdf.set_font("Arial", size=11)

    for q, a in questionnaire_data.items():
        pdf.cell(200, 7, txt=f"{q}: {a}", ln=True)

    pdf.ln(5)

    # Results section
    pdf.set_font("Arial", size=12)
    pdf.cell(200, 8, txt="Performance Results:", ln=True)
    pdf.set_font("Arial", size=11)

    for k, v in result_data.items():
        pdf.cell(200, 7, txt=f"{k}: {v}", ln=True)

    file_path = f"/home/pi/tpj_result_{int(time.time())}.pdf"
    pdf.output(file_path)
    print("[PDF] Saved:", file_path)
    return file_path





# -------------------- APPLY DISPLAY STATE --------------------

def apply_segment_state(state):
    global SEGMENT_ACTIVE
    if state == "ON":
        SEGMENT_ACTIVE = True
        tm_show("0000")
    else:
        SEGMENT_ACTIVE = False
        tm.show("    ")


# -------------------- IOT LISTENER --------------------

def wait_for_iot(expected_actions, oled_msg=["Waiting IoT..."]):
    """
    Blocks until dashboard sends one of expected_actions.
    """
    oled_text(oled_msg)

    s = socket.socket()
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    s.bind(("0.0.0.0", 5005))
    s.listen(1)

    while True:
        conn, addr = s.accept()
        try:
            data = conn.recv(1024).decode().strip()
            cmd = json.loads(data)
            if cmd.get("action") in expected_actions:
                conn.close()
                s.close()
                return cmd
        except:
            pass
        conn.close()


# -------------------- MAIN TEST SESSION --------------------

def run_test_session():
    # Questionnaire
    qdata = run_questionnaire()

    # IoT: 7-seg ON/OFF
    cmd = wait_for_iot(
        ["set_display"],
        ["IoT Control", "Waiting display", "ON or OFF"]
    )
    apply_segment_state(cmd.get("state","ON"))
    oled_text([f"7-seg: {cmd.get('state','ON')}", "OK"])
    time.sleep(1)

    # IoT: start / skip sobriety
    cmd = wait_for_iot(
        ["start","skip"],
        ["Waiting for decision", "START or SKIP"]
    )
    if cmd["action"] == "start":
        passed = sobriety_test()
        if not passed:
            oled_text(["Sobriety Failed", "Restart from PC"])
            wait_for_iot(["restart"], ["Waiting...", "Restart required"])
            return True
    else:
        oled_text(["Sobriety skipped"])
        time.sleep(1)

    # Difficulty selection
    level = select_difficulty()

    # Ready screen
    oled_text(["Ready? #=Yes *=No"])
    while True:
        ch = keypad_read()
        if ch == '#': break
        if ch == '*':
            oled_text(["Return home..."])
            time.sleep(0.8)
            return True
        time.sleep(0.02)

    # Start timer
   # Auto-calc total test duration
    global TOTAL_SECONDS
    TOTAL_SECONDS = compute_required_time()
    start_test_timer()


    # Run waves
    res = play_waves()

    while SEGMENT_ACTIVE and time_left_seconds() > 0:
        time.sleep(0.1)

    # Stop timer
    stop_test_timer()
    if SEGMENT_ACTIVE:
        tm.show("0000")

    # Final scoring
    final_score = round(BASELINE_SCORE * DIFF_BASE + res["score"], 1)
    passed = final_score >= PASS_THRESH

    # Show OLED summary
    oled_text([
        "=== RESULTS ===",
        f"Hits: {res['hits']}",
        f"Miss: {res['misses']}",
        f"Wrong:{res['wrong']}",
        f"Final:{final_score}"
    ])

    # Generate PDF
    pdf_file = generate_pdf(
    {
        "Difficulty": level,
        "Hits": res["hits"],
        "Misses": res["misses"],
        "Wrong": res["wrong"],
        "Score": res["score"],
        "Final": final_score,
        "Passed": passed
    },
    qdata   
    )


    # Print JSON for debugging
    print(json.dumps({
        "questionnaire": qdata,
        "difficulty": level,
        "result_raw": res,
        "final": final_score,
        "pass": passed,
        "pdf": pdf_file
    }, indent=2))

    # IoT restart
    wait_for_iot(
        ["restart"],
        ["Session done", "Press restart on PC"]
    )
    return True


# -------------------- PROGRAM ENTRY --------------------

def main():
    atexit.register(GPIO.cleanup)

    oled_text([
        '"Science is    ',
        ' the truest    ',
        ' guide in life"',
        ' - Ataturk     '
    ])
    time.sleep(3)

    if SEGMENT_ACTIVE:
        tm_show("SB  ")

    while True:
        try:
            run_test_session()
        except Exception as e:
            print("ERROR:", e)
            oled_text(["ERROR", str(e)[:14]])
            time.sleep(1.5)



#   PDF SOCKET SERVER 


def pdf_server():
   
    PDF_PORT = 5007
    s = socket.socket()
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    s.bind(("0.0.0.0", PDF_PORT))
    s.listen(1)
    print("[PDF SERVER] Listening on port 5007")

    while True:
        conn, addr = s.accept()
        try:
            req = conn.recv(1024).decode().strip()

            if req == "get_pdf":

                
                pdf_files = [f for f in os.listdir("/home/pi") if f.startswith("tpj_result") and f.endswith(".pdf")]
                if not pdf_files:
                    conn.send(b"NOFILE")
                    conn.close()
                    continue

                pdf_files.sort()
                latest = pdf_files[-1]
                path = "/home/pi/" + latest

                with open(path, "rb") as f:
                    pdf_data = f.read()

                
                conn.send(str(len(pdf_data)).encode() + b"\n")
                time.sleep(0.1)

                
                conn.sendall(pdf_data)

        except Exception as e:
            print("[PDF SERVER ERROR]", e)
        finally:
            conn.close()


threading.Thread(target=pdf_server, daemon=True).start()



# -------------------- START PROGRAM --------------------

if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
    finally:
        try:
            bus0.close()
        except:
            pass
        GPIO.cleanup()

