from flask import Flask, request, render_template_string, send_file
import socket, json, time, os

app = Flask(__name__)

# Raspberry Pi IP 
PI_IP = "192.168.137.187"
PI_PORT_CMD = 5005       
PI_PORT_PERF = 5006      



# SEND COMMAND TO PI

def send_to_pi(payload):
    s = socket.socket()
    s.settimeout(3)
    try:
        s.connect((PI_IP, PI_PORT_CMD))
        s.send(json.dumps(payload).encode())
    except:
        print("[ERROR] Failed to send command to Pi.")
    finally:
        s.close()



# READ LIVE PERFORMANCE FROM PI

def request_perf():
    s = socket.socket()
    s.settimeout(2)
    try:
        s.connect((PI_IP, PI_PORT_PERF))
        data = s.recv(100000).decode()
        return json.loads(data)
    except:
        return {"distance": [], "time": [], "hits": [], "misses": []}
    finally:
        s.close()


def fetch_pdf_from_pi():
    PDF_PORT = 5007
    s = socket.socket()
    s.settimeout(5)

    try:
        s.connect((PI_IP, PDF_PORT))
        s.send(b"get_pdf")

       
        header = s.recv(128).decode().strip()
        if header == "NOFILE":
            print("[PDF] Pi says no file.")
            return None

        size = int(header)
        pdf_data = b""

       
        while len(pdf_data) < size:
            chunk = s.recv(4096)
            if not chunk:
                break
            pdf_data += chunk

        return pdf_data

    except Exception as e:
        print("[PDF ERROR]", e)
        return None

    finally:
        s.close()




# FRONTEND HTML 


HTML = """
<!DOCTYPE html>
<html>
<head>
<title>TPJ Dashboard</title>

<script src="https://cdn.jsdelivr.net/npm/chart.js"></script>

<style>
    :root {
        --bg: #f2f2f7;
        --glass: rgba(255,255,255,0.25);
        --blur: saturate(180%) blur(20px);
        --radius: 18px;
        --blue: #0A84FF;
        --red: #FF453A;
        --purple: #BF5AF2;
        --orange: #FF9F0A;
        --green: #30D158;
        --shadow: 0 8px 30px rgba(0,0,0,0.12);
        --font: -apple-system, BlinkMacSystemFont, "SF Pro Text",
                "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
    }

    body {
        margin:0;
        padding:0;
        background: var(--bg);
        font-family: var(--font);
        display:flex;
        justify-content:center;
        align-items:flex-start;
        overflow-y:auto;
    }

    .card {
        width: 430px;
        padding: 30px 35px;
        background: var(--glass);
        backdrop-filter: var(--blur);
        border-radius: var(--radius);
        box-shadow: var(--shadow);
        text-align:center;
        margin: 30px;
    }

    h1 {
        font-size: 24px;
        margin-bottom: 20px;
        font-weight: 600;
        color: #111;
    }

    button {
        width: 100%;
        padding: 15px;
        margin: 8px 0;
        border:none;
        border-radius: var(--radius);
        color:white;
        cursor:pointer;
        font-size:17px;
        font-weight:600;
        box-shadow: 0 4px 12px rgba(0,0,0,0.15);
    }

    .seg-on { background: var(--green); }
    .seg-off { background: var(--red); }
    .start { background: var(--blue); }
    .skip { background: var(--purple); }
    .restart { background: var(--orange); }
    .pdf { background: black; }

    canvas {
        width: 100%;
        max-width: 380px;
        margin: 20px auto;
        background:white;
        padding:10px;
        border-radius: 12px;
        box-shadow: var(--shadow);
    }
</style>
</head>

<body>

<div class="card">

    <h1>Smart Rehab Reflex & Memory Trainer</h1>

    <button class="seg-on" onclick="sendDisplay('ON')">Enable 7-Segment</button>
    <button class="seg-off" onclick="sendDisplay('OFF')">Disable 7-Segment</button>

    <button class="start" onclick="sendSimple('start')">Start Test</button>
    <button class="skip" onclick="sendSimple('skip')">Skip Sobriety</button>

    <button class="restart" onclick="sendSimple('restart')">Restart System</button>

    <button class="pdf" onclick="downloadPDF()">Download PDF</button>

    <canvas id="distanceChart"></canvas>
    <canvas id="hitMissChart"></canvas>

</div>

<script>

function sendDisplay(state){
    fetch('/send', {
        method:'POST',
        headers:{'Content-Type':'application/json'},
        body: JSON.stringify({ action:"set_display", state:state })
    });
}

function sendSimple(action){
    fetch('/send', {
        method:'POST',
        headers:{'Content-Type':'application/json'},
        body: JSON.stringify({ action:action })
    });
}

function downloadPDF(){
    window.location = "/download_pdf";
}

let distanceChart, hitChart;

function setupCharts(){
    const distCtx = document.getElementById("distanceChart").getContext("2d");
    const hitCtx = document.getElementById("hitMissChart").getContext("2d");

    distanceChart = new Chart(distCtx, {
        type: 'line',
        data: {
            labels: [],
            datasets: [{
                label: "Distance (cm)",
                data: [],
                borderWidth: 2,
                borderColor: "blue"
            }]
        }
    });

    hitChart = new Chart(hitCtx, {
        type: 'line',
        data: {
            labels: [],
            datasets: [
                { label: "Hits", data: [], borderWidth: 2, borderColor:"green" },
                { label: "Misses", data: [], borderWidth: 2, borderColor:"red" }
            ]
        }
    });
}

async function updateCharts(){
    let res = await fetch("/perf");
    let data = await res.json();

    distanceChart.data.labels = data.time;
    distanceChart.data.datasets[0].data = data.distance;
    distanceChart.update();

    hitChart.data.labels = data.time;
    hitChart.data.datasets[0].data = data.hits;
    hitChart.data.datasets[1].data = data.misses;
    hitChart.update();
}

setupCharts();
setInterval(updateCharts, 1200);

</script>

</body>
</html>
"""




# FLASK ROUTES


@app.route("/")
def home():
    return render_template_string(HTML)


@app.route("/send", methods=["POST"])
def send():
    payload = request.json
    send_to_pi(payload)
    return "OK"


@app.route("/perf")
def perf():
    return request_perf()
    


@app.route("/download_pdf")
def download_pdf():
    pdf_data = fetch_pdf_from_pi()
    if pdf_data is None:
        return "No PDF available from Pi."

    filename = "TPJ_Result.pdf"
    with open(filename, "wb") as f:
        f.write(pdf_data)

    return send_file(filename, as_attachment=True)




# START DASHBOARD


if __name__ == "__main__":
    print("Dashboard running on http://localhost:8000")
    app.run(host="0.0.0.0", port=8000)
