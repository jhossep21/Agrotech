#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
🔌 Monitor Serial Inteligente con IA de Voz
Compatible con Python 3.8 - 3.12
Funciona incluso si speech_recognition falla (modo voz opcional)

Autor: TecniJavi
Fecha: 2026
"""

# ================= IMPORTACIONES CON MANEJO DE ERRORES =================
import sys
if sys.stdout.encoding.lower() != 'utf-8':
    try:
        sys.stdout.reconfigure(encoding='utf-8')
    except AttributeError:
        pass

from flask import Flask, render_template_string, jsonify, request
import serial
import serial.tools.list_ports
import threading
import time
import json
import os
from datetime import datetime
import statistics
import pyttsx3

# speech_recognition es OPCIONAL - la app funciona SIN él si falla la instalación
try:
    import speech_recognition as sr
    SPEECH_AVAILABLE = True
    print("✅ speech_recognition cargado correctamente")
except ImportError:
    SPEECH_AVAILABLE = False
    print("⚠️ speech_recognition no disponible - reconocimiento de voz por navegador seguirá funcionando")
except Exception as e:
    SPEECH_AVAILABLE = False
    print(f"⚠️ Error con speech_recognition: {e} - Funcionalidad de voz limitada")

from io import StringIO
import csv

app = Flask(__name__)

# ================= CONFIGURACIÓN =================
SERIAL_PORT = os.getenv('SERIAL_PORT', 'COM3')
BAUD_RATE = int(os.getenv('BAUD_RATE', 115200))
DATA_FILE = os.getenv('DATA_FILE', 'data.json')
ALARM_THRESHOLD_PERCENT = float(os.getenv('ALARM_THRESHOLD', 60))
MAX_ADC_VALUE = 4095
AUTO_SAVE_INTERVAL = int(os.getenv('AUTO_SAVE_INTERVAL', 5))
MAX_HISTORY_IN_MEMORY = int(os.getenv('MAX_HISTORY', 1000))

# ================= VARIABLES GLOBALES =================
latest_value = 0
is_connected = False
serial_connection = None
lock = threading.Lock()
data_history = []
alarm_active = False
last_alarm_time = 0
ALARM_COOLDOWN = 10

# ================= INICIALIZAR VOZ (TTS) =================
engine = None
VOICE_ENABLED = False

def init_voice_engine():
    """Inicializa pyttsx3 para síntesis de voz"""
    global engine, VOICE_ENABLED
    try:
        engine = pyttsx3.init()
        engine.setProperty('rate', 140)
        engine.setProperty('volume', 0.95)
        voices = engine.getProperty('voices')
        for voice in voices:
            if 'spanish' in voice.name.lower() or 'es-' in voice.id.lower():
                engine.setProperty('voice', voice.id)
                break
        VOICE_ENABLED = True
        print("✅ Motor de síntesis de voz (TTS) inicializado")
    except Exception as e:
        VOICE_ENABLED = False
        print(f"⚠️ pyttsx3 no disponible: {e}")

init_voice_engine()

# ================= GESTIÓN DE ARCHIVOS =================
def ensure_data_file():
    if not os.path.exists(DATA_FILE):
        with open(DATA_FILE, 'w', encoding='utf-8') as f:
            json.dump([], f, ensure_ascii=False, indent=2)

ensure_data_file()

# ================= PLANTILLA HTML =================
HTML_TEMPLATE = """
<!DOCTYPE html>
<html lang="es">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>🔌 Monitor Serial Inteligente - {{ port }}</title>
    <script src="https://cdn.jsdelivr.net/npm/chart.js"></script>
    <style>
        * { margin: 0; padding: 0; box-sizing: border-box; }
        body {
            font-family: 'Segoe UI', system-ui, sans-serif;
            background: linear-gradient(135deg, #1a1a2e 0%, #16213e 50%, #0f3460 100%);
            min-height: 100vh;
            color: #fff;
            padding: 15px;
        }
        .container { max-width: 1400px; margin: 0 auto; }
        h1 {
            text-align: center;
            margin: 15px 0 25px;
            text-shadow: 0 2px 10px rgba(0,0,0,0.3);
            font-size: 1.8em;
        }
        .grid {
            display: grid;
            grid-template-columns: repeat(auto-fit, minmax(350px, 1fr));
            gap: 15px;
            margin-bottom: 15px;
        }
        .panel {
            background: rgba(255, 255, 255, 0.08);
            backdrop-filter: blur(12px);
            border-radius: 16px;
            padding: 18px;
            border: 1px solid rgba(255, 255, 255, 0.15);
            box-shadow: 0 8px 32px rgba(0, 0, 0, 0.3);
        }
        .panel h3 {
            margin-bottom: 15px;
            padding-bottom: 10px;
            border-bottom: 1px solid rgba(255,255,255,0.1);
            font-size: 1.2em;
        }
        .gauge-container {
            position: relative;
            width: 220px;
            height: 220px;
            margin: 0 auto 15px;
        }
        .gauge-bg {
            position: absolute;
            width: 100%;
            height: 100%;
            border-radius: 50%;
            background: conic-gradient(
                from 180deg,
                #ff4757 0deg,
                #ffa502 72deg,
                #2ed573 144deg,
                #1e90ff 216deg,
                #70a1ff 288deg
            );
            mask: radial-gradient(transparent 58%, black 59%);
            -webkit-mask: radial-gradient(transparent 58%, black 59%);
            transform: rotate(-90deg);
        }
        .gauge-center {
            position: absolute;
            top: 50%; left: 50%;
            transform: translate(-50%, -50%);
            width: 150px; height: 150px;
            background: rgba(26, 26, 46, 0.9);
            border-radius: 50%;
            display: flex;
            flex-direction: column;
            justify-content: center;
            align-items: center;
            border: 3px solid rgba(255,255,255,0.2);
        }
        .value-display {
            font-size: 2.5em;
            font-weight: 700;
            color: #fff;
        }
        .needle {
            position: absolute;
            bottom: 50%; left: 50%;
            width: 3px; height: 95px;
            background: linear-gradient(to top, #ff6b6b, #fff);
            transform-origin: bottom center;
            transform: translateX(-50%) rotate(-90deg);
            border-radius: 2px;
            transition: transform 0.4s cubic-bezier(0.4, 0, 0.2, 1);
            z-index: 10;
            box-shadow: 0 0 10px rgba(255,107,107,0.5);
        }
        .status {
            text-align: center;
            padding: 10px 20px;
            border-radius: 25px;
            font-weight: 600;
            margin: 10px 0;
            transition: all 0.3s;
        }
        .status.connected { background: #2ed573; color: #0a1929; }
        .status.disconnected { background: #ff4757; color: #2c0a14; }
        .alarm {
            background: #ff4757 !important;
            color: white !important;
            animation: blink 0.6s infinite alternate;
            box-shadow: 0 0 20px rgba(255,71,87,0.7);
        }
        @keyframes blink {
            from { opacity: 1; transform: scale(1); }
            to { opacity: 0.85; transform: scale(1.02); }
        }
        .alarm-text {
            text-align: center;
            color: #ff6b6b;
            font-weight: 600;
            margin: 8px 0;
            min-height: 24px;
        }
        .chart-container {
            position: relative;
            height: 280px;
            width: 100%;
        }
        .controls {
            display: flex;
            gap: 8px;
            flex-wrap: wrap;
            margin-top: 12px;
        }
        button {
            padding: 9px 16px;
            border: none;
            border-radius: 10px;
            background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
            color: white;
            cursor: pointer;
            font-size: 0.95em;
            font-weight: 500;
            transition: all 0.25s;
            display: flex;
            align-items: center;
            gap: 5px;
        }
        button:hover {
            transform: translateY(-2px);
            box-shadow: 0 5px 20px rgba(102, 126, 234, 0.4);
        }
        button:active { transform: translateY(0); }
        button.secondary {
            background: rgba(255,255,255,0.15);
        }
        button.danger {
            background: linear-gradient(135deg, #ff416c 0%, #ff4b2b 100%);
        }
        .input-group {
            display: flex;
            gap: 8px;
            margin: 12px 0;
        }
        input[type="text"] {
            flex: 1;
            padding: 10px 14px;
            border-radius: 10px;
            border: 2px solid rgba(255,255,255,0.2);
            background: rgba(0,0,0,0.2);
            color: white;
            font-size: 1em;
            transition: border-color 0.3s;
        }
        input[type="text"]:focus {
            outline: none;
            border-color: #667eea;
        }
        input[type="text"]::placeholder { color: rgba(255,255,255,0.5); }
        .results {
            margin-top: 12px;
            padding: 14px;
            background: rgba(0,0,0,0.25);
            border-radius: 12px;
            min-height: 60px;
            border-left: 4px solid #667eea;
        }
        .results strong { color: #764ba2; }
        .stats-grid {
            display: grid;
            grid-template-columns: repeat(auto-fit, minmax(120px, 1fr));
            gap: 10px;
            margin-top: 12px;
        }
        .stat-box {
            background: rgba(255,255,255,0.08);
            padding: 12px;
            border-radius: 10px;
            text-align: center;
            border: 1px solid rgba(255,255,255,0.1);
        }
        .stat-label { font-size: 0.8em; color: #a0aec0; }
        .stat-value { font-size: 1.4em; font-weight: 700; margin-top: 4px; color: #fff; }
        .table-container {
            max-height: 280px;
            overflow-y: auto;
            margin-top: 10px;
            border-radius: 10px;
            border: 1px solid rgba(255,255,255,0.1);
        }
        .history-table {
            width: 100%;
            border-collapse: collapse;
            font-size: 0.9em;
        }
        .history-table th, .history-table td {
            padding: 10px 12px;
            text-align: left;
            border-bottom: 1px solid rgba(255,255,255,0.1);
        }
        .history-table th {
            background: rgba(0,0,0,0.3);
            position: sticky;
            top: 0;
            font-weight: 600;
        }
        .history-table tr:hover { background: rgba(255,255,255,0.05); }
        .voice-indicator {
            display: inline-flex;
            align-items: center;
            gap: 6px;
            padding: 4px 10px;
            background: rgba(46, 213, 115, 0.2);
            border-radius: 20px;
            font-size: 0.85em;
            margin-left: 10px;
        }
        .voice-dot {
            width: 8px; height: 8px;
            background: #2ed573;
            border-radius: 50%;
            animation: pulse 1.2s infinite;
        }
        @keyframes pulse {
            0%, 100% { opacity: 1; transform: scale(1); }
            50% { opacity: 0.6; transform: scale(1.3); }
        }
        .voice-disabled {
            background: rgba(255, 71, 87, 0.2);
            color: #ff6b6b;
        }
        .voice-disabled .voice-dot {
            background: #ff6b6b;
            animation: none;
        }
        @media (max-width: 768px) {
            .grid { grid-template-columns: 1fr; }
            .gauge-container { width: 180px; height: 180px; }
            .gauge-center { width: 120px; height: 120px; }
            .value-display { font-size: 2em; }
            h1 { font-size: 1.4em; }
        }
        ::-webkit-scrollbar { width: 8px; height: 8px; }
        ::-webkit-scrollbar-track { background: rgba(255,255,255,0.05); border-radius: 4px; }
        ::-webkit-scrollbar-thumb { background: rgba(255,255,255,0.3); border-radius: 4px; }
        ::-webkit-scrollbar-thumb:hover { background: rgba(255,255,255,0.5); }
    </style>
</head>
<body>
    <div class="container">
        <h1>🔌 Monitor Serial Inteligente - Puerto {{ port }}</h1>
        
        <div class="grid">
            <!-- Panel del Medidor -->
            <div class="panel">
                <h3>📊 Medidor en Tiempo Real</h3>
                <div class="gauge-container">
                    <div class="gauge-bg"></div>
                    <div class="needle" id="needle"></div>
                    <div class="gauge-center">
                        <div class="value-display" id="value">0</div>
                        <div style="font-size: 0.85em; color: #a0aec0;">ADC (0-4095)</div>
                    </div>
                </div>
                <div id="status" class="status disconnected">⚡ Desconectado</div>
                <div class="alarm-text" id="alarmStatus"></div>
                <div style="text-align: center; margin-top: 8px;">
                    <span id="voiceBadge" class="voice-indicator {% if not voice_enabled %}voice-disabled{% endif %}">
                        <span class="voice-dot"></span>
                        {% if voice_enabled %}🔊 TTS Activo{% else %}🔇 TTS Inactivo{% endif %}
                    </span>
                </div>
            </div>
            
            <!-- Panel del Gráfico -->
            <div class="panel">
                <h3>📈 Gráfico en Tiempo Real</h3>
                <div class="chart-container">
                    <canvas id="realtimeChart"></canvas>
                </div>
                <div class="controls">
                    <button onclick="clearChart()">🗑️ Limpiar</button>
                    <button onclick="saveToFile()">💾 Guardar Ahora</button>
                    <button class="secondary" onclick="toggleGraphRange()">📐 Escala</button>
                </div>
            </div>
            
            <!-- Panel de Análisis con Voz -->
            <div class="panel" style="grid-column: 1 / -1;">
                <h3>🧠 Análisis Inteligente (Voz + Texto)</h3>
                <div class="input-group">
                    <input type="text" id="queryInput" 
                           placeholder="❓ Pregunta: 'promedio', 'suma total', 'valor máximo', '¿cuántos registros?', 'mediana'..."
                           onkeypress="if(event.key==='Enter') analyzeData()">
                    <button onclick="analyzeData()">🔍 Analizar</button>
                    <button class="secondary" onclick="startVoiceRecognition()" title="Habla tu pregunta">
                        🎤 Voz
                    </button>
                </div>
                <div class="results" id="analysisResults">
                    💡 <em>Escribe o di una pregunta sobre los datos. Ejemplos:<br>
                    • "¿Cuál es el promedio de las lecturas?"<br>
                    • "Suma todos los valores"<br>
                    • "¿Cuál fue el valor máximo registrado?"<br>
                    • "Muéstrame la mediana"</em>
                </div>
                
                <h4 style="margin: 20px 0 12px; font-size: 1.1em;">📋 Estadísticas Rápidas</h4>
                <div class="stats-grid" id="quickStats">
                    <div class="stat-box">
                        <div class="stat-label">📦 Registros</div>
                        <div class="stat-value" id="totalCount">0</div>
                    </div>
                    <div class="stat-box">
                        <div class="stat-label">📊 Promedio</div>
                        <div class="stat-value" id="avgValue">0</div>
                    </div>
                    <div class="stat-box">
                        <div class="stat-label">🔝 Máximo</div>
                        <div class="stat-value" id="maxValue">0</div>
                    </div>
                    <div class="stat-box">
                        <div class="stat-label">🔻 Mínimo</div>
                        <div class="stat-value" id="minValue">0</div>
                    </div>
                    <div class="stat-box">
                        <div class="stat-label">⚖️ Mediana</div>
                        <div class="stat-value" id="medianValue">0</div>
                    </div>
                    <div class="stat-box">
                        <div class="stat-label">🎯 Umbral</div>
                        <div class="stat-value" id="thresholdValue">{{ threshold }}</div>
                    </div>
                </div>
            </div>
            
            <!-- Panel de Datos Guardados -->
            <div class="panel" style="grid-column: 1 / -1;">
                <h3>💾 Historial Guardado ({{ data_file }})</h3>
                <div class="controls">
                    <button onclick="loadSavedData()">📂 Cargar Datos</button>
                    <button onclick="exportData()">📥 Exportar CSV</button>
                    <button onclick="exportJSON()">📄 Exportar JSON</button>
                    <button class="danger" onclick="clearSavedData()">🗑️ Borrar Todo</button>
                    <button class="secondary" onclick="refreshSavedData()">🔄 Actualizar</button>
                </div>
                <div class="table-container">
                    <table class="history-table" id="savedDataTable">
                        <thead>
                            <tr>
                                <th>🕐 Fecha/Hora</th>
                                <th>🔢 Valor ADC</th>
                                <th>⚡ Voltaje (V)</th>
                                <th>📈 Porcentaje</th>
                                <th>⚠️ Estado</th>
                            </tr>
                        </thead>
                        <tbody id="savedDataBody">
                            <tr><td colspan="5" style="text-align: center; padding: 20px;">
                                👆 Presiona "📂 Cargar Datos" para ver el historial guardado
                            </td></tr>
                        </tbody>
                    </table>
                </div>
            </div>
        </div>
    </div>

    <script>
        const ctx = document.getElementById('realtimeChart').getContext('2d');
        const chart = new Chart(ctx, {
            type: 'line',
            data: {
                labels: [],
                datasets: [{
                    label: 'Valor ADC',
                    data: [],
                    borderColor: '#667eea',
                    backgroundColor: 'rgba(102, 126, 234, 0.15)',
                    borderWidth: 2.5,
                    tension: 0.4,
                    fill: true,
                    pointRadius: 2,
                    pointHoverRadius: 5
                }]
            },
            options: {
                responsive: true,
                maintainAspectRatio: false,
                animation: { duration: 0 },
                scales: {
                    y: {
                        beginAtZero: true,
                        max: {{ max_adc }},
                        grid: { color: 'rgba(255,255,255,0.08)' },
                        ticks: { color: '#cbd5e0' }
                    },
                    x: {
                        grid: { color: 'rgba(255,255,255,0.08)' },
                        ticks: { color: '#cbd5e0', maxTicksLimit: 8, font: {size: 10} }
                    }
                },
                plugins: {
                    legend: { labels: { color: '#fff', font: {size: 11} }, display: false },
                    tooltip: {
                        backgroundColor: 'rgba(26, 26, 46, 0.95)',
                        titleColor: '#fff',
                        bodyColor: '#cbd5e0',
                        borderColor: 'rgba(102, 126, 234, 0.5)',
                        borderWidth: 1
                    }
                }
            }
        });

        let lastValue = 0;
        let alarmActive = false;
        let graphFullScale = false;
        const maxDataPoints = 60;
        const threshold = {{ max_adc }} * {{ alarm_threshold }} / 100;

        function updateDisplay(data) {
            const value = data.value;
            const maxAdc = {{ max_adc }};
            
            document.getElementById('value').textContent = value.toLocaleString();
            const angle = -90 + (value / maxAdc) * 180;
            document.getElementById('needle').style.transform = `translateX(-50%) rotate(${angle}deg)`;
            
            const statusEl = document.getElementById('status');
            const alarmEl = document.getElementById('alarmStatus');
            
            if (data.connected) {
                statusEl.textContent = '🟢 Conectado a ' + data.port;
                statusEl.className = 'status connected';
                
                if (value > threshold) {
                    if (!alarmActive) {
                        alarmActive = true;
                        statusEl.classList.add('alarm');
                        const percentage = ((value/maxAdc)*100).toFixed(1);
                        alarmEl.textContent = `⚠️ ALARMA: ${percentage}% - Valor crítico`;
                        speakText(`Alarma activada. Valor crítico: ${value}, ${percentage} por ciento`);
                    }
                } else {
                    alarmActive = false;
                    statusEl.classList.remove('alarm');
                    alarmEl.textContent = '';
                }
            } else {
                statusEl.textContent = '🔴 Desconectado';
                statusEl.className = 'status disconnected';
                alarmEl.textContent = '';
                alarmActive = false;
            }
            
            if (data.connected && Math.abs(value - lastValue) > 5) {
                const now = new Date().toLocaleTimeString('es-ES', { hour: '2-digit', minute: '2-digit', second: '2-digit' });
                chart.data.labels.push(now);
                chart.data.datasets[0].data.push(value);
                if (chart.data.labels.length > maxDataPoints) {
                    chart.data.labels.shift();
                    chart.data.datasets[0].data.shift();
                }
                chart.update('none');
                lastValue = value;
            }
            if (data.stats) updateQuickStats(data.stats);
        }

        function updateQuickStats(stats) {
            if (!stats) return;
            document.getElementById('totalCount').textContent = stats.count.toLocaleString();
            document.getElementById('avgValue').textContent = Math.round(stats.avg).toLocaleString();
            document.getElementById('maxValue').textContent = stats.max.toLocaleString();
            document.getElementById('minValue').textContent = stats.min.toLocaleString();
            document.getElementById('medianValue').textContent = Math.round(stats.median).toLocaleString();
        }

        function speakText(text) {
            fetch('/api/speak', {
                method: 'POST',
                headers: {'Content-Type': 'application/json'},
                body: JSON.stringify({text: text})
            }).catch(err => console.error('Error voz:', err));
        }

        function startVoiceRecognition() {
            if (!('webkitSpeechRecognition' in window) && !('SpeechRecognition' in window)) {
                alert('❌ Tu navegador no soporta reconocimiento de voz.\\n\\nUsa Google Chrome o Edge.');
                return;
            }
            const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;
            const recognition = new SpeechRecognition();
            recognition.lang = 'es-ES';
            recognition.interimResults = false;
            recognition.maxAlternatives = 1;
            
            const voiceBadge = document.getElementById('voiceBadge');
            const originalText = voiceBadge.innerHTML;
            voiceBadge.innerHTML = '<span class="voice-dot"></span>🎙️ Escuchando...';
            
            recognition.start();
            
            recognition.onresult = function(event) {
                const transcript = event.results[0][0].transcript.trim();
                document.getElementById('queryInput').value = transcript;
                analyzeData();
                voiceBadge.innerHTML = originalText;
            };
            recognition.onerror = function(event) {
                console.error('Error voz:', event.error);
                voiceBadge.innerHTML = originalText;
                if (event.error !== 'no-speech') alert('⚠️ Error voz: ' + event.error);
            };
            recognition.onend = function() { voiceBadge.innerHTML = originalText; };
        }

        async function analyzeData() {
            const query = document.getElementById('queryInput').value.trim();
            if (!query) {
                document.getElementById('analysisResults').innerHTML = '⚠️ <em>Escribe una pregunta primero</em>';
                return;
            }
            const resultsEl = document.getElementById('analysisResults');
            resultsEl.innerHTML = '🔄 <em>Analizando...</em>';
            
            try {
                const response = await fetch('/api/analyze', {
                    method: 'POST',
                    headers: {'Content-Type': 'application/json'},
                    body: JSON.stringify({query: query})
                });
                const result = await response.json();
                resultsEl.innerHTML = `<strong>❓ Pregunta:</strong> ${query}<br><strong>✅ Respuesta:</strong> ${result.result}<br><em style="color: #a0aec0; margin-top: 5px; display: block;">${result.explanation}</em>`;
                if (result.speak && {{ 'true' if voice_enabled else 'false' }}) speakText(result.speak);
            } catch (error) {
                console.error('Error análisis:', error);
                resultsEl.textContent = '❌ Error al procesar la consulta.';
            }
        }

        async function loadSavedData() {
            const tbody = document.getElementById('savedDataBody');
            tbody.innerHTML = '<tr><td colspan="5" style="text-align: center;">⏳ Cargando...</td></tr>';
            try {
                const response = await fetch('/api/saved_data');
                const data = await response.json();
                if (data.error) throw new Error(data.error);
                if (data.length === 0) {
                    tbody.innerHTML = '<tr><td colspan="5" style="text-align: center; padding: 30px;">📭 No hay datos guardados</td></tr>';
                    return;
                }
                tbody.innerHTML = '';
                data.slice(-100).reverse().forEach(row => {
                    const tr = document.createElement('tr');
                    const isAlarm = row.value > threshold;
                    tr.innerHTML = `<td>${row.timestamp.replace('T', ' ').substring(0, 19)}</td><td><strong>${row.value.toLocaleString()}</strong></td><td>${row.voltage} V</td><td>${row.percentage}%</td><td>${isAlarm ? '<span style="color: #ff6b6b; font-weight: 600;">⚠️ ALARMA</span>' : '✅ Normal'}</td>`;
                    tbody.appendChild(tr);
                });
            } catch (error) {
                tbody.innerHTML = `<tr><td colspan="5" style="text-align: center; color: #ff6b6b;">❌ Error: ${error.message}</td></tr>`;
            }
        }

        function refreshSavedData() { loadSavedData(); speakText('Datos actualizados'); }
        function clearChart() { chart.data.labels = []; chart.data.datasets[0].data = []; chart.update(); speakText('Gráfico limpiado'); }
        
        function toggleGraphRange() {
            const yScale = chart.options.scales.y;
            if (graphFullScale) {
                yScale.max = {{ max_adc }};
                graphFullScale = false;
                speakText('Escala completa');
            } else {
                const values = chart.data.datasets[0].data;
                if (values.length > 0) {
                    const maxVal = Math.max(...values);
                    yScale.max = Math.min(maxVal * 1.2, {{ max_adc }});
                }
                graphFullScale = true;
                speakText('Auto-escala');
            }
            chart.update();
        }

        function saveToFile() {
            fetch('/api/save_manual', {method: 'POST'})
                .then(r => r.json())
                .then(data => {
                    if (data.success) { alert('✅ Datos guardados'); speakText('Datos guardados'); }
                    else alert('❌ Error: ' + (data.error || 'Desconocido'));
                })
                .catch(() => alert('❌ Error de conexión'));
        }

        function exportData() { window.open('/api/export_csv', '_blank'); speakText('Exportando CSV'); }
        function exportJSON() { window.open('/api/export_json', '_blank'); speakText('Exportando JSON'); }
        
        function clearSavedData() {
            if (confirm('⚠️ ¿Borrar TODOS los datos guardados?')) {
                fetch('/api/clear_data', {method: 'POST'})
                    .then(r => r.json())
                    .then(data => {
                        if (data.success) { alert('✅ Datos eliminados'); speakText('Datos borrados'); loadSavedData(); }
                        else alert('❌ Error: ' + data.error);
                    });
            }
        }

        setInterval(async () => {
            try {
                const response = await fetch('/api/data');
                const data = await response.json();
                updateDisplay(data);
            } catch (error) { console.error('Error actualización:', error); }
        }, 250);

        setInterval(() => { fetch('/api/auto_save', {method: 'POST'}).catch(()=>{}); }, {{ auto_save_interval }}000);

        window.addEventListener('load', () => {
            fetch('/api/data').then(r => r.json()).then(data => { if (data.stats) updateQuickStats(data.stats); });
        });
    </script>
</body>
</html>
"""

# ================= HILO DE LECTURA SERIAL =================
def read_serial():
    global latest_value, is_connected, serial_connection, data_history, alarm_active, last_alarm_time
    
    while True:
        try:
            if serial_connection is None or not serial_connection.is_open:
                try:
                    serial_connection = serial.Serial(SERIAL_PORT, BAUD_RATE, timeout=1)
                    serial_connection.reset_input_buffer()
                    is_connected = True
                    print(f"✅ Conectado a {SERIAL_PORT} @ {BAUD_RATE} baud")
                except serial.SerialException as e:
                    if is_connected:
                        print(f"❌ Error conexión: {e}")
                        is_connected = False
                    time.sleep(3)
                    continue
            
            if serial_connection.in_waiting > 0:
                line = serial_connection.readline().decode('utf-8', errors='ignore').strip()
                if not line: continue
                try:
                    value = int(line)
                    value = max(0, min(MAX_ADC_VALUE, value))
                    
                    with lock:
                        latest_value = value
                        timestamp = datetime.now()
                        data_history.append({
                            'timestamp': timestamp.isoformat(),
                            'value': value,
                            'voltage': round((value / MAX_ADC_VALUE) * 3.3, 3),
                            'percentage': round((value / MAX_ADC_VALUE) * 100, 2),
                            'alarm': value > (MAX_ADC_VALUE * ALARM_THRESHOLD_PERCENT / 100)
                        })
                        if len(data_history) > MAX_HISTORY_IN_MEMORY:
                            data_history = data_history[-MAX_HISTORY_IN_MEMORY:]
                    
                    current_time = time.time()
                    threshold_val = MAX_ADC_VALUE * ALARM_THRESHOLD_PERCENT / 100
                    if value > threshold_val:
                        if not alarm_active or (current_time - last_alarm_time) > ALARM_COOLDOWN:
                            alarm_active = True
                            last_alarm_time = current_time
                            percentage = (value / MAX_ADC_VALUE) * 100
                            print(f"🚨 ALARMA: {value} ({percentage:.1f}%)")
                            if VOICE_ENABLED:
                                threading.Thread(target=lambda: speak_alarma(value, percentage), daemon=True).start()
                    else:
                        alarm_active = False
                    print(f"📊 ADC: {value} | {(value/MAX_ADC_VALUE)*100:.1f}%")
                except ValueError:
                    if line and not line.isspace(): print(f"💬 Mensaje: {line}")
        except Exception as e:
            print(f"⚠️ Error serial: {type(e).__name__}: {e}")
            if serial_connection and serial_connection.is_open:
                try: serial_connection.close()
                except: pass
            serial_connection = None
            is_connected = False
            time.sleep(2)

def speak_alarma(value, percentage):
    if engine and VOICE_ENABLED:
        try:
            engine.say(f"Alarma. Valor crítico: {value}. Porcentaje: {percentage:.0f} por ciento")
            engine.runAndWait()
        except: pass

# ================= ESTADÍSTICAS =================
def get_stats():
    if not data_history:
        return {'count': 0, 'avg': 0, 'max': 0, 'min': 0, 'median': 0, 'std': 0}
    values = [d['value'] for d in data_history]
    return {
        'count': len(values),
        'avg': round(statistics.mean(values), 2) if values else 0,
        'max': max(values) if values else 0,
        'min': min(values) if values else 0,
        'median': round(statistics.median(values), 2) if values else 0,
        'std': round(statistics.stdev(values), 2) if len(values) > 1 else 0
    }

# ================= RUTAS FLASK =================
@app.route('/')
def index():
    return render_template_string(
        HTML_TEMPLATE,
        port=SERIAL_PORT,
        voice_enabled=VOICE_ENABLED,
        max_adc=MAX_ADC_VALUE,
        alarm_threshold=ALARM_THRESHOLD_PERCENT,
        threshold=int(MAX_ADC_VALUE * ALARM_THRESHOLD_PERCENT / 100),
        data_file=DATA_FILE,
        auto_save_interval=AUTO_SAVE_INTERVAL
    )

@app.route('/api/data')
def get_data():
    with lock:
        stats = get_stats()
        return jsonify({
            'value': latest_value,
            'connected': is_connected,
            'port': SERIAL_PORT,
            'baud_rate': BAUD_RATE,
            'stats': stats,
            'threshold': int(MAX_ADC_VALUE * ALARM_THRESHOLD_PERCENT / 100)
        })

@app.route('/api/speak', methods=['POST'])
def speak():
    if not VOICE_ENABLED or not engine:
        return jsonify({'success': False, 'error': 'Voz no disponible'})
    data = request.get_json() or {}
    text = data.get('text', '').strip()
    if not text:
        return jsonify({'success': False, 'error': 'Texto vacío'})
    def speak_thread():
        try:
            engine.say(text)
            engine.runAndWait()
        except Exception as e: print(f"❌ Error TTS: {e}")
    threading.Thread(target=speak_thread, daemon=True).start()
    return jsonify({'success': True})

@app.route('/api/analyze', methods=['POST'])
def analyze():
    data = request.get_json() or {}
    query = data.get('query', '').lower().strip()
    if not query:
        return jsonify({'result': '❓ Consulta vacía', 'explanation': 'Escribe una pregunta', 'speak': 'Por favor, formula una pregunta'})
    
    stats = get_stats()
    values = [d['value'] for d in data_history] if data_history else []
    
    patterns = {
        'suma': {'keywords': ['suma', 'sumar', 'total', 'adición', 'adicion', 'sumatoria'],
                 'handler': lambda: (f"📊 Suma total: {sum(values):,}", f"Suma de {len(values)} valores", f"La suma total es {sum(values):,}")},
        'promedio': {'keywords': ['promedio', 'media', 'average', 'mean', 'prom'],
                     'handler': lambda: (f"📈 Promedio: {stats['avg']:,.2f}", f"Media de {stats['count']} lecturas", f"El promedio es {stats['avg']:,.0f}")},
        'mediana': {'keywords': ['mediana', 'valor central', 'medio', 'centro'],
                    'handler': lambda: (f"⚖️ Mediana: {stats['median']:,.0f}", f"Valor central de la distribución", f"La mediana es {stats['median']:,.0f}")},
        'maximo': {'keywords': ['máximo', 'maximo', 'mayor', 'max', 'pico', 'tope'],
                   'handler': lambda: (f"🔝 Máximo: {stats['max']:,}", f"Lectura más alta registrada", f"El valor máximo es {stats['max']:,}")},
        'minimo': {'keywords': ['mínimo', 'minimo', 'menor', 'min', 'bajo'],
                   'handler': lambda: (f"🔻 Mínimo: {stats['min']:,}", f"Lectura más baja registrada", f"El valor mínimo es {stats['min']:,}")},
        'cantidad': {'keywords': ['cantidad', 'cuántos', 'cuantos', 'registros', 'lecturas', 'número', 'numero'],
                     'handler': lambda: (f"📦 Registros: {stats['count']:,}", f"Número de lecturas en memoria", f"Hay {stats['count']:,} registros")},
        'desviacion': {'keywords': ['desviación', 'desviacion', 'std', 'dispersión', 'dispersion'],
                       'handler': lambda: (f"📐 Desviación: {stats['std']:,.2f}", f"Medida de dispersión", f"La desviación es {stats['std']:,.0f}" if stats['std'] > 0 else "Se necesitan más datos")},
        'alarma': {'keywords': ['alarma', 'alerta', 'umbral', 'límite', 'limite', 'crítico', 'critico'],
                   'handler': lambda: (f"⚠️ Umbral: {int(MAX_ADC_VALUE * ALARM_THRESHOLD_PERCENT / 100):,} ({ALARM_THRESHOLD_PERCENT}%)", f"Actual: {latest_value:,} | {'🚨 CRÍTICO' if latest_value > (MAX_ADC_VALUE * ALARM_THRESHOLD_PERCENT / 100) else '✅ Normal'}", f"Umbral de alarma: {ALARM_THRESHOLD_PERCENT} por ciento")},
        'voltaje': {'keywords': ['voltaje', 'voltios', 'voltage', 'volt', 'tensión', 'tension'],
                    'handler': lambda: (f"⚡ Voltaje: {(latest_value / MAX_ADC_VALUE) * 3.3:.3f} V", f"ADC {latest_value} × 3.3V / {MAX_ADC_VALUE}", f"Voltaje actual: {(latest_value / MAX_ADC_VALUE) * 3.3:.2f} voltios")},
        'porcentaje': {'keywords': ['porcentaje', '%', 'percent', 'proporción', 'proporcion'],
                       'handler': lambda: (f"📊 Porcentaje: {(latest_value / MAX_ADC_VALUE) * 100:.2f}%", f"Relación respecto a {MAX_ADC_VALUE}", f"Representa {(latest_value / MAX_ADC_VALUE) * 100:.1f} por ciento del máximo")}
    }
    
    for key, config in patterns.items():
        if any(kw in query for kw in config['keywords']):
            result, explanation, speak_text = config['handler']()
            return jsonify({'result': result, 'explanation': explanation, 'speak': speak_text if VOICE_ENABLED else None})
    
    suggestions = ["promedio", "suma", "máximo", "mínimo", "mediana", "cantidad", "voltaje", "porcentaje"]
    return jsonify({
        'result': '❓ Consulta no reconocida',
        'explanation': f"Prueba con: {', '.join(suggestions)}",
        'speak': "No entendí. Pregunta por: promedio, suma, máximo, mínimo, mediana, cantidad, voltaje o porcentaje."
    })

@app.route('/api/auto_save', methods=['POST'])
def auto_save():
    global data_history
    if not data_history:
        return jsonify({'success': True, 'message': 'Sin datos nuevos', 'saved': 0})
    try:
        existing_data = []
        if os.path.exists(DATA_FILE):
            try:
                with open(DATA_FILE, 'r', encoding='utf-8') as f:
                    content = f.read().strip()
                    if content: existing_data = json.loads(content)
            except: existing_data = []
        with lock:
            existing_data.extend(data_history)
            new_count = len(data_history)
            data_history = []
        temp_file = DATA_FILE + '.tmp'
        with open(temp_file, 'w', encoding='utf-8') as f:
            json.dump(existing_data, f, ensure_ascii=False, indent=2)
        os.replace(temp_file, DATA_FILE)
        print(f"💾 Auto-guardado: {new_count} nuevos | Total: {len(existing_data)}")
        return jsonify({'success': True, 'saved': len(existing_data), 'new': new_count})
    except Exception as e:
        print(f"❌ Error auto_save: {e}")
        if os.path.exists(DATA_FILE + '.tmp'):
            try: os.remove(DATA_FILE + '.tmp')
            except: pass
        return jsonify({'success': False, 'error': str(e)})

@app.route('/api/save_manual', methods=['POST'])
def save_manual(): return auto_save()

@app.route('/api/saved_data')
def get_saved_data():
    try:
        if not os.path.exists(DATA_FILE): return jsonify([])
        with open(DATA_FILE, 'r', encoding='utf-8') as f:
            data = json.load(f)
        return jsonify(data) if isinstance(data, list) else jsonify([])
    except Exception as e:
        print(f"❌ Error leyendo datos: {e}")
        return jsonify({'error': str(e)})

@app.route('/api/export_csv')
def export_csv():
    try:
        if not os.path.exists(DATA_FILE): return "No hay datos", 404
        with open(DATA_FILE, 'r', encoding='utf-8') as f: data = json.load(f)
        if not data: return "Sin datos", 404
        output = StringIO()
        writer = csv.writer(output)
        writer.writerow(['timestamp', 'value_adc', 'voltage_v', 'percentage', 'alarm'])
        for row in data:
            writer.writerow([row.get('timestamp',''), row.get('value',0), row.get('voltage',0), row.get('percentage',0), 'SI' if row.get('alarm',False) else 'NO'])
        timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
        return output.getvalue(), 200, {'Content-Type': 'text/csv; charset=utf-8', 'Content-Disposition': f'attachment; filename=serial_data_{timestamp}.csv'}
    except Exception as e: return f"Error CSV: {e}", 500

@app.route('/api/export_json')
def export_json_route():
    try:
        if not os.path.exists(DATA_FILE): return jsonify({'error': 'Sin datos'}), 404
        with open(DATA_FILE, 'r', encoding='utf-8') as f: data = json.load(f)
        timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
        return jsonify(data), 200, {'Content-Disposition': f'attachment; filename=serial_data_{timestamp}.json'}
    except Exception as e: return jsonify({'error': str(e)}), 500

@app.route('/api/clear_data', methods=['POST'])
def clear_data():
    try:
        with open(DATA_FILE, 'w', encoding='utf-8') as f: json.dump([], f, ensure_ascii=False)
        global data_history
        with lock: data_history = []
        print("🗑️ Datos eliminados")
        return jsonify({'success': True})
    except Exception as e: return jsonify({'success': False, 'error': str(e)})

# ================= INICIO =================
def start_serial_thread():
    thread = threading.Thread(target=read_serial, daemon=True, name="SerialReader")
    thread.start()
    print(f"🧵 Hilo serial iniciado")

def list_available_ports():
    ports = serial.tools.list_ports.comports()
    if not ports:
        print("⚠️ No se detectaron puertos seriales")
        return []
    print("\n📋 Puertos disponibles:")
    for i, port in enumerate(ports, 1):
        print(f"   {i}. {port.device} - {port.description}")
        if port.manufacturer: print(f"      Fabricante: {port.manufacturer}")
    return [p.device for p in ports]

if __name__ == '__main__':
    print("\n" + "="*60)
    print("🔌 MONITOR SERIAL INTELIGENTE CON IA DE VOZ")
    print("="*60)
    print(f"⚙️ Configuración:")
    print(f"   • Puerto: {SERIAL_PORT}")
    print(f"   • Baud: {BAUD_RATE}")
    print(f"   • Archivo: {DATA_FILE}")
    print(f"   • Alarma: {ALARM_THRESHOLD_PERCENT}% ({int(MAX_ADC_VALUE * ALARM_THRESHOLD_PERCENT / 100)} ADC)")
    print(f"   • Auto-save: cada {AUTO_SAVE_INTERVAL}s")
    print(f"   • TTS: {'✅ Habilitado' if VOICE_ENABLED else '❌ Deshabilitado'}")
    print(f"   • Speech Recognition: {'✅ Disponible' if SPEECH_AVAILABLE else '⚠️ Opcional (navegador)'}")
    
    available = list_available_ports()
    if SERIAL_PORT not in available and available:
        print(f"\n⚠️ {SERIAL_PORT} no detectado - verifica conexión")
    
    start_serial_thread()
    print(f"\n🌐 Servidor en: http://localhost:5000")
    print(f"📱 Accesible desde red local")
    print(f"\n💡 Uso:")
    print(f"   • 🎤 Haz clic para preguntar por voz (navegador)")
    print(f"   • 🔊 Respuestas por voz con pyttsx3")
    print(f"   • 📊 Escribe: 'promedio', 'suma', 'máximo', etc.")
    print(f"\n🛑 Detener: Ctrl+C")
    print("="*60 + "\n")
    
    try:
        app.run(host='0.0.0.0', port=5000, debug=False, threaded=True, use_reloader=False)
    except KeyboardInterrupt:
        print("\n👋 Cerrando...")
        if serial_connection and serial_connection.is_open: serial_connection.close()
        print("✅ Finalizado")