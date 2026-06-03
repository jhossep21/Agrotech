from flask import Flask, render_template_string, jsonify
import serial
import serial.tools.list_ports
import threading
import time

app = Flask(__name__)

# Configuración del puerto serial (ajusta según tu sistema)
SERIAL_PORT = 'COM3'  # En Windows: 'COM3', En Linux/Mac: '/dev/ttyUSB0' o '/dev/ttyACM0'
BAUD_RATE = 115200    # Debe coincidir con el baud rate del ESP32/Arduino

# Variables globales para almacenar datos
latest_value = 0
is_connected = False
serial_connection = None

HTML_TEMPLATE = """
<!DOCTYPE html>
<html lang="es">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Lectura Potenciómetro - ESP32/Arduino</title>
    <style>
        * {
            margin: 0;
            padding: 0;
            box-sizing: border-box;
        }
        
        body {
            font-family: 'Segoe UI', Tahoma, Geneva, Verdana, sans-serif;
            background: linear-gradient(135deg, #1e3c72 0%, #2a5298 100%);
            min-height: 100vh;
            display: flex;
            justify-content: center;
            align-items: center;
            color: white;
        }
        
        .container {
            background: rgba(255, 255, 255, 0.1);
            backdrop-filter: blur(10px);
            border-radius: 20px;
            padding: 40px;
            box-shadow: 0 8px 32px 0 rgba(31, 38, 135, 0.37);
            border: 1px solid rgba(255, 255, 255, 0.18);
            text-align: center;
            min-width: 400px;
        }
        
        h1 {
            margin-bottom: 10px;
            font-size: 2em;
            text-shadow: 2px 2px 4px rgba(0,0,0,0.3);
        }
        
        .subtitle {
            color: #a0c4ff;
            margin-bottom: 30px;
            font-size: 0.9em;
        }
        
        .gauge-container {
            position: relative;
            width: 300px;
            height: 300px;
            margin: 30px auto;
        }
        
        .gauge-bg {
            position: absolute;
            width: 100%;
            height: 100%;
            border-radius: 50%;
            background: conic-gradient(
                from 180deg,
                #ff4444 0deg,
                #ffaa00 60deg,
                #44ff44 120deg,
                #00aaff 180deg
            );
            mask: radial-gradient(transparent 60%, black 61%);
            -webkit-mask: radial-gradient(transparent 60%, black 61%);
            transform: rotate(-90deg);
        }
        
        .gauge-center {
            position: absolute;
            top: 50%;
            left: 50%;
            transform: translate(-50%, -50%);
            width: 200px;
            height: 200px;
            background: rgba(0, 0, 0, 0.3);
            border-radius: 50%;
            display: flex;
            flex-direction: column;
            justify-content: center;
            align-items: center;
            box-shadow: inset 0 0 20px rgba(0,0,0,0.5);
        }
        
        .value-display {
            font-size: 4em;
            font-weight: bold;
            color: #fff;
            text-shadow: 0 0 10px rgba(255,255,255,0.5);
        }
        
        .value-label {
            font-size: 1.2em;
            color: #a0c4ff;
            margin-top: 5px;
        }
        
        .needle {
            position: absolute;
            bottom: 50%;
            left: 50%;
            width: 4px;
            height: 120px;
            background: linear-gradient(to top, #fff, #ff4444);
            transform-origin: bottom center;
            transform: translateX(-50%) rotate(-90deg);
            border-radius: 2px;
            transition: transform 0.3s ease-out;
            box-shadow: 0 0 10px rgba(255,255,255,0.5);
            z-index: 10;
        }
        
        .needle::after {
            content: '';
            position: absolute;
            bottom: -10px;
            left: 50%;
            transform: translateX(-50%);
            width: 20px;
            height: 20px;
            background: #fff;
            border-radius: 50%;
            box-shadow: 0 0 10px rgba(255,255,255,0.8);
        }
        
        .status {
            margin-top: 20px;
            padding: 10px 20px;
            border-radius: 25px;
            font-weight: bold;
            display: inline-block;
            transition: all 0.3s;
        }
        
        .status.connected {
            background: #44ff44;
            color: #003300;
            box-shadow: 0 0 15px rgba(68, 255, 68, 0.5);
        }
        
        .status.disconnected {
            background: #ff4444;
            color: #330000;
            box-shadow: 0 0 15px rgba(255, 68, 68, 0.5);
        }
        
        .info-panel {
            margin-top: 30px;
            display: grid;
            grid-template-columns: 1fr 1fr;
            gap: 15px;
        }
        
        .info-box {
            background: rgba(255,255,255,0.1);
            padding: 15px;
            border-radius: 10px;
            border: 1px solid rgba(255,255,255,0.2);
        }
        
        .info-label {
            font-size: 0.8em;
            color: #a0c4ff;
            text-transform: uppercase;
            letter-spacing: 1px;
        }
        
        .info-value {
            font-size: 1.5em;
            font-weight: bold;
            margin-top: 5px;
        }
        
        .progress-bar {
            width: 100%;
            height: 10px;
            background: rgba(255,255,255,0.2);
            border-radius: 5px;
            margin-top: 20px;
            overflow: hidden;
        }
        
        .progress-fill {
            height: 100%;
            background: linear-gradient(90deg, #ff4444, #ffaa00, #44ff44, #00aaff);
            border-radius: 5px;
            transition: width 0.3s ease-out;
            box-shadow: 0 0 10px rgba(255,255,255,0.3);
        }
        
        @keyframes pulse {
            0%, 100% { opacity: 1; }
            50% { opacity: 0.7; }
        }
        
        .updating {
            animation: pulse 0.5s ease-in-out;
        }
    </style>
</head>
<body>
    <div class="container">
        <h1>🔌 Monitor Serial</h1>
        <div class="subtitle">Potenciómetro ESP32/Arduino - Puerto {{ port }}</div>
        
        <div class="gauge-container">
            <div class="gauge-bg"></div>
            <div class="needle" id="needle"></div>
            <div class="gauge-center">
                <div class="value-display" id="value">0</div>
                <div class="value-label">Valor ADC</div>
            </div>
        </div>
        
        <div class="progress-bar">
            <div class="progress-fill" id="progressBar" style="width: 0%"></div>
        </div>
        
        <div id="status" class="status disconnected">Desconectado</div>
        
        <div class="info-panel">
            <div class="info-box">
                <div class="info-label">Voltaje</div>
                <div class="info-value" id="voltage">0.00 V</div>
            </div>
            <div class="info-box">
                <div class="info-label">Porcentaje</div>
                <div class="info-value" id="percentage">0%</div>
            </div>
        </div>
    </div>

    <script>
        let lastValue = 0;
        
        function updateDisplay(data) {
            const value = data.value;
            const maxAdc = 4095;  // ESP32: 4095, Arduino: 1023
            
            // Actualizar valor numérico
            document.getElementById('value').textContent = value;
            
            // Calcular ángulo de la aguja (-90 a 90 grados)
            const angle = -90 + (value / maxAdc) * 180;
            document.getElementById('needle').style.transform = 
                `translateX(-50%) rotate(${angle}deg)`;
            
            // Actualizar barra de progreso
            const percent = (value / maxAdc) * 100;
            document.getElementById('progressBar').style.width = `${percent}%`;
            
            // Calcular voltaje (asumiendo 3.3V para ESP32)
            const voltage = (value / maxAdc) * 3.3;
            document.getElementById('voltage').textContent = 
                voltage.toFixed(2) + ' V';
            document.getElementById('percentage').textContent = 
                Math.round(percent) + '%';
            
            // Actualizar estado
            const statusEl = document.getElementById('status');
            if (data.connected) {
                statusEl.textContent = 'Conectado';
                statusEl.className = 'status connected';
            } else {
                statusEl.textContent = 'Desconectado';
                statusEl.className = 'status disconnected';
            }
            
            // Efecto de actualización
            document.getElementById('value').classList.add('updating');
            setTimeout(() => {
                document.getElementById('value').classList.remove('updating');
            }, 500);
        }
        
        // Actualizar cada 100ms
        setInterval(async () => {
            try {
                const response = await fetch('/api/data');
                const data = await response.json();
                updateDisplay(data);
            } catch (error) {
                console.error('Error:', error);
                document.getElementById('status').textContent = 'Error de conexión';
                document.getElementById('status').className = 'status disconnected';
            }
        }, 100);
    </script>
</body>
</html>
"""

def read_serial():
    """Hilo dedicado a leer datos del puerto serial"""
    global latest_value, is_connected, serial_connection
    
    while True:
        try:
            if serial_connection is None or not serial_connection.is_open:
                # Intentar conectar
                serial_connection = serial.Serial(SERIAL_PORT, BAUD_RATE, timeout=1)
                is_connected = True
                print(f"✅ Conectado a {SERIAL_PORT} @ {BAUD_RATE} baud")
            
            # Leer línea del serial
            if serial_connection.in_waiting > 0:
                line = serial_connection.readline().decode('utf-8').strip()
                try:
                    # Intentar convertir a entero
                    value = int(line)
                    latest_value = max(0, min(4095, value))  # Limitar a rango válido
                    print(f"📊 Valor recibido: {latest_value}")
                except ValueError:
                    # Si no es número, ignorar (puede ser debug del ESP32)
                    if line:
                        print(f"ℹ️  Mensaje: {line}")
                        
        except serial.SerialException as e:
            if is_connected:
                print(f"❌ Desconectado: {e}")
                is_connected = False
            if serial_connection:
                try:
                    serial_connection.close()
                except:
                    pass
                serial_connection = None
            time.sleep(2)  # Esperar antes de reintentar
            
        except Exception as e:
            print(f"⚠️  Error: {e}")
            time.sleep(0.1)

@app.route('/')
def index():
    return render_template_string(HTML_TEMPLATE, port=SERIAL_PORT)

@app.route('/api/data')
def get_data():
    return jsonify({
        'value': latest_value,
        'connected': is_connected,
        'port': SERIAL_PORT,
        'baud_rate': BAUD_RATE
    })

@app.route('/api/ports')
def list_ports():
    """Lista todos los puertos seriales disponibles"""
    ports = list(serial.tools.list_ports.comports())
    return jsonify([{
        'device': p.device,
        'description': p.description,
        'hwid': p.hwid
    } for p in ports])

def start_serial_thread():
    """Iniciar hilo de lectura serial"""
    thread = threading.Thread(target=read_serial, daemon=True)
    thread.start()

if __name__ == '__main__':
    print("🔧 Iniciando servidor de lectura serial...")
    print(f"   Puerto configurado: {SERIAL_PORT}")
    print(f"   Baud rate: {BAUD_RATE}")
    print("\n📋 Puertos disponibles:")
    for port in serial.tools.list_ports.comports():
        print(f"   - {port.device}: {port.description}")
    
    start_serial_thread()
    
    print("\n🌐 Abre tu navegador en: http://localhost:5000")
    print("   Presiona Ctrl+C para detener\n")
    
    app.run(host='0.0.0.0', port=5000, debug=False, threaded=True)