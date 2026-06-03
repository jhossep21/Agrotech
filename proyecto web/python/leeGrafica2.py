from flask import Flask, render_template_string, jsonify
import serial
import serial.tools.list_ports
import threading
import time
import re

app = Flask(__name__)

# --- CONFIGURACIÓN ---
SERIAL_PORT = 'COM3'      # Puerto COM3
BAUD_RATE = 115200
THRESHOLD_PERCENT = 60    
MAX_ADC = 4095            

# Variables globales
latest_value = 0          # Valor raw (0-4095)
latest_percent = 0.0      # Valor calculado (0-100)
is_connected = False
serial_connection = None
lock = threading.Lock()
led_state = False

HTML_TEMPLATE = """
<!DOCTYPE html>
<html lang="es">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Monitor Potenciómetro (0-100%)</title>
    <script src="https://cdn.jsdelivr.net/npm/chart.js"></script>
    <style>
        * { margin: 0; padding: 0; box-sizing: border-box; }
        body {
            font-family: 'Segoe UI', Tahoma, Geneva, Verdana, sans-serif;
            background: linear-gradient(135deg, #1e3c72 0%, #2a5298 100%);
            min-height: 100vh;
            display: flex;
            justify-content: center;
            align-items: center;
            color: white;
            padding: 20px;
        }
        .container {
            background: rgba(255, 255, 255, 0.1);
            backdrop-filter: blur(10px);
            border-radius: 20px;
            padding: 30px;
            box-shadow: 0 8px 32px 0 rgba(31, 38, 135, 0.37);
            border: 1px solid rgba(255, 255, 255, 0.18);
            text-align: center;
            width: 100%;
            max-width: 600px;
        }
        h1 { margin-bottom: 5px; font-size: 1.8em; text-shadow: 2px 2px 4px rgba(0,0,0,0.3); }
        .subtitle { color: #a0c4ff; margin-bottom: 20px; font-size: 0.9em; }
        
        /* Gauge */
        .gauge-container {
            position: relative;
            width: 250px;
            height: 250px;
            margin: 20px auto;
        }
        .gauge-bg {
            position: absolute;
            width: 100%;
            height: 100%;
            border-radius: 50%;
            background: conic-gradient(from 180deg, #ff4444 0deg, #ffaa00 60deg, #44ff44 120deg, #00aaff 180deg);
            mask: radial-gradient(transparent 60%, black 61%);
            -webkit-mask: radial-gradient(transparent 60%, black 61%);
            transform: rotate(-90deg);
        }
        .gauge-center {
            position: absolute;
            top: 50%; left: 50%;
            transform: translate(-50%, -50%);
            width: 170px; height: 170px;
            background: rgba(0, 0, 0, 0.3);
            border-radius: 50%;
            display: flex;
            flex-direction: column;
            justify-content: center;
            align-items: center;
            box-shadow: inset 0 0 20px rgba(0,0,0,0.5);
        }
        .value-display { font-size: 3em; font-weight: bold; color: #fff; }
        .value-label { font-size: 1em; color: #a0c4ff; }
        .needle {
            position: absolute; bottom: 50%; left: 50%;
            width: 4px; height: 100px;
            background: linear-gradient(to top, #fff, #ff4444);
            transform-origin: bottom center;
            transform: translateX(-50%) rotate(-90deg);
            border-radius: 2px;
            transition: transform 0.2s ease-out;
            z-index: 10;
        }
        .needle::after {
            content: ''; position: absolute; bottom: -8px; left: 50%;
            transform: translateX(-50%);
            width: 16px; height: 16px;
            background: #fff; border-radius: 50%;
        }

        /* Gráfica */
        .chart-container {
            position: relative;
            height: 200px;
            width: 100%;
            margin-top: 25px;
            background: rgba(0, 0, 0, 0.2);
            border-radius: 15px;
            padding: 10px;
        }

        /* Estados */
        .status-badge {
            margin-top: 15px;
            padding: 8px 20px;
            border-radius: 20px;
            font-weight: bold;
            display: inline-block;
            font-size: 0.9em;
        }
        .status-connected { background: #44ff44; color: #003300; box-shadow: 0 0 10px rgba(68, 255, 68, 0.4); }
        .status-disconnected { background: #ff4444; color: #330000; }
        
        .led-indicator {
            margin-top: 10px;
            font-size: 0.9em;
            padding: 5px 15px;
            border-radius: 15px;
            background: rgba(255,255,255,0.1);
            display: inline-block;
        }
        .led-on { color: #44ff44; text-shadow: 0 0 5px #44ff44; border: 1px solid #44ff44; }
        .led-off { color: #ffaaaa; border: 1px solid #ff4444; }

        .info-grid {
            display: grid;
            grid-template-columns: 1fr 1fr;
            gap: 10px;
            margin-top: 20px;
        }
        .info-box {
            background: rgba(255,255,255,0.1);
            padding: 10px;
            border-radius: 10px;
        }
        .info-label { font-size: 0.75em; color: #a0c4ff; text-transform: uppercase; }
        .info-value { font-size: 1.2em; font-weight: bold; }
    </style>
</head>
<body>
    <div class="container">
        <h1>📈 Monitor 0-100%</h1>
        <div class="subtitle">Puerto: {{ port }} | Umbral LED: 60%</div>
       
        <!-- Medidor -->
        <div class="gauge-container">
            <div class="gauge-bg"></div>
            <div class="needle" id="needle"></div>
            <div class="gauge-center">
                <div class="value-display" id="value">0</div>
                <div class="value-label">Porcentaje (%)</div>
            </div>
        </div>

        <!-- Indicadores -->
        <div>
            <div id="status" class="status-badge status-disconnected">Desconectado</div>
            <div id="ledStatus" class="led-indicator led-off">LED: APAGADO</div>
        </div>

        <!-- Gráfica -->
        <div class="chart-container">
            <canvas id="liveChart"></canvas>
        </div>
       
        <!-- Info Detallada -->
        <div class="info-grid">
            <div class="info-box">
                <div class="info-label">Voltaje</div>
                <div class="info-value" id="voltage">0.00 V</div>
            </div>
            <div class="info-box">
                <div class="info-label">Valor ADC Raw</div>
                <div class="info-value" id="rawAdc">0</div>
            </div>
        </div>
    </div>

    <script>
        // Configuración Gráfica
        const ctx = document.getElementById('liveChart').getContext('2d');
        const maxDataPoints = 50; 
        let historyLabels = [];
        let historyData = [];

        const liveChart = new Chart(ctx, {
            type: 'line',
            data: {
                labels: historyLabels,
                datasets: [{
                    label: 'Señal (%)',
                    data: historyData,
                    borderColor: '#00aaff',
                    backgroundColor: 'rgba(0, 170, 255, 0.2)',
                    borderWidth: 2,
                    pointRadius: 0,
                    pointHoverRadius: 4,
                    fill: true,
                    tension: 0.4
                }]
            },
            options: {
                responsive: true,
                maintainAspectRatio: false,
                animation: { duration: 0 },
                scales: {
                    x: { display: false },
                    y: {
                        beginAtZero: true,
                        min: 0,
                        max: 100,  // EJE Y FIJO DE 0 A 100
                        grid: { color: 'rgba(255, 255, 255, 0.1)' },
                        ticks: { 
                            color: '#a0c4ff', 
                            font: { size: 10 },
                            stepSize: 10, // Saltos de 10 en 10
                            callback: function(value) { return value + '%'; }
                        }
                    }
                },
                plugins: {
                    legend: { display: false },
                    tooltip: {
                        callbacks: {
                            label: function(context) {
                                return context.parsed.y.toFixed(1) + '%';
                            }
                        }
                    }
                }
            }
        });

        function updateDisplay(data) {
            const rawValue = data.value;
            const percent = data.percent; // Recibimos el porcentaje ya calculado desde Python
            
            // 1. Actualizar Gauge
            document.getElementById('value').textContent = Math.round(percent);
            const angle = -90 + (percent / 100) * 180;
            document.getElementById('needle').style.transform = `translateX(-50%) rotate(${angle}deg)`;
           
            // 2. Métricas
            const voltage = (rawValue / 4095) * 3.3;
            const isLedOn = percent > 60;

            document.getElementById('voltage').textContent = voltage.toFixed(2) + ' V';
            document.getElementById('rawAdc').textContent = rawValue;
           
            // 3. Estado LED
            const ledEl = document.getElementById('ledStatus');
            if (isLedOn) {
                ledEl.textContent = "LED: ENCENDIDO (>60%)";
                ledEl.className = "led-indicator led-on";
            } else {
                ledEl.textContent = "LED: APAGADO (<60%)";
                ledEl.className = "led-indicator led-off";
            }

            // 4. Estado Conexión
            const statusEl = document.getElementById('status');
            if (data.connected) {
                statusEl.textContent = 'Conectado';
                statusEl.className = 'status-badge status-connected';
            } else {
                statusEl.textContent = 'Desconectado';
                statusEl.className = 'status-badge status-disconnected';
            }
           
            // 5. Actualizar Gráfica (SOLO con el valor de 0 a 100)
            const now = new Date().toLocaleTimeString();
            
            if (historyLabels.length >= maxDataPoints) {
                historyLabels.shift();
                historyData.shift();
            }
            
            historyLabels.push(now);
            historyData.push(percent); // Aquí entra el valor 0-100, no el raw
            
            liveChart.update();
        }
       
        setInterval(async () => {
            try {
                const response = await fetch('/api/data');
                const data = await response.json();
                updateDisplay(data);
            } catch (error) {
                console.error('Error:', error);
                document.getElementById('status').textContent = 'Error Servidor';
                document.getElementById('status').className = 'status-badge status-disconnected';
            }
        }, 100);
    </script>
</body>
</html>
"""

def read_serial():
    global latest_value, latest_percent, is_connected, serial_connection, led_state
    
    while True:
        try:
            if serial_connection is None or not serial_connection.is_open:
                try:
                    serial_connection = serial.Serial(SERIAL_PORT, BAUD_RATE, timeout=1)
                    is_connected = True
                    print(f"✅ Conectado a {SERIAL_PORT}")
                except serial.SerialException as e:
                    is_connected = False
                    serial_connection = None
                    print(f"⏳ Esperando puerto {SERIAL_PORT}... ({e})")
                    time.sleep(2)
                    continue
            
            if serial_connection.in_waiting > 0:
                line = serial_connection.readline().decode('utf-8', errors='ignore').strip()
                
                # Extraer números
                numbers = re.findall(r'\d+', line)
                
                if numbers:
                    try:
                        val = int(numbers[0]) 
                        
                        if 0 <= val <= 4095:
                            # CALCULAR PORCENTAJE AQUÍ
                            percent_val = (val / 4095) * 100.0
                            
                            with lock:
                                latest_value = val
                                latest_percent = percent_val  # Guardamos el valor 0-100
                                led_state = percent_val > THRESHOLD_PERCENT
                            
                    except ValueError:
                        pass
                elif line:
                    # Ignorar mensajes de texto que no sean números
                    pass

        except Exception as e:
            if is_connected:
                print(f"❌ Error: {e}")
                is_connected = False
            if serial_connection:
                try:
                    serial_connection.close()
                except:
                    pass
                serial_connection = None
            time.sleep(1)

@app.route('/')
def index():
    return render_template_string(HTML_TEMPLATE, port=SERIAL_PORT)

@app.route('/api/data')
def get_data():
    with lock:
        return jsonify({
            'value': latest_value,       # Valor raw (0-4095) para info
            'percent': latest_percent,   # Valor porcentaje (0-100) PARA LA GRÁFICA
            'connected': is_connected,
            'led_on': led_state,
            'port': SERIAL_PORT
        })

if __name__ == '__main__':
    print("🚀 Iniciando Servidor (Gráfica 0-100%)...")
    print(f"   Puerto Serial: {SERIAL_PORT}")
    print(f"   Baud Rate: {BAUD_RATE}")
    print("\n💡 Abre el navegador en: http://localhost:5000\n")
    
    thread = threading.Thread(target=read_serial, daemon=True)
    thread.start()
    
    app.run(host='0.0.0.0', port=5000, debug=False, threaded=True)