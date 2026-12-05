/**
 * Main WebGL Renderer
 *
 * Sets up WebGL2 context, loads shaders, runs the 60+ FPS SDF raymarching loop,
 * and supports an optional real-time ASCII Art render mode.
 */

import { loadShaderProgram, getUniformLocations, getAttributeLocations } from './shader-loader.js';
import { getCharacterGeometry } from './characters.js';
import { AnimationController, AnimationPresets } from './animations.js';

const LIGHTING_PRESETS = {
    default: { ambient: 0.12, diffuse: 0.72, specular: 0.25, specularPower: 18.0 },
    dramatic: { ambient: 0.05, diffuse: 0.85, specular: 0.60, specularPower: 32.0 },
    soft: { ambient: 0.30, diffuse: 0.60, specular: 0.10, specularPower: 8.0 },
    metallic: { ambient: 0.08, diffuse: 0.50, specular: 0.90, specularPower: 64.0 },
    flat: { ambient: 0.80, diffuse: 0.20, specular: 0.00, specularPower: 4.0 },
    noir: { ambient: 0.02, diffuse: 0.95, specular: 0.30, specularPower: 24.0 },
    cartoon: { ambient: 0.20, diffuse: 0.80, specular: 0.40, specularPower: 12.0 },
    subsurface: { ambient: 0.15, diffuse: 0.75, specular: 0.15, specularPower: 10.0 },
};

const ASCII_RAMP = ' .,:;i1tfLCG08@';

class LiquidASCIIRenderer {
    constructor(canvas, asciiOverlay = null) {
        this.canvas = canvas;
        this.asciiOverlay = asciiOverlay;
        this.gl = null;
        this.program = null;
        this.uniforms = {};
        this.attributes = {};
        this.vao = null;
        this.quadBuffer = null;

        // Animation state
        this.time = 0;
        this.lastFrameTime = 0;
        this.frameCount = 0;
        this.fps = 0;

        // Camera state (FOV in degrees!)
        this.cameraDistance = 3.8;
        this.cameraFOV = 48.0;
        this.autoRotate = true;
        this.rotationSpeed = 0.5;
        this.cameraAngle = 0;

        // Character & expression state
        this.currentCharacter = 'default';
        this.characterGeometry = getCharacterGeometry('default');
        this.smile = 0.0;
        this.eyebrowRaise = 0.0;
        this.expressionShowcase = true;

        // Live Audio / TTS Lip-Sync state
        this.audioCtx = null;
        this.analyser = null;
        this.timeData = null;
        this.freqData = null;
        this.liveAudioActive = false;
        this.micStream = null;
        this.micSource = null;
        this.activeAudioEl = null;
        this.speechSynthActive = false;
        this.speechOpenTarget = 0.0;
        this.liveMouthOpen = 0.0;
        this.liveMouthWidth = 0.30;

        // Lighting state
        this.lighting = { ...LIGHTING_PRESETS.default };

        // Cel-shading & ASCII mode state
        this.celShading = false;
        this.celBands = 3;
        this.asciiMode = true;

        // Animation controller
        this.animationController = new AnimationController();
        this.animationsEnabled = true;

        // Pixel readback buffer for ASCII mode
        this._asciiCols = 84;
        this._asciiRows = 42;
        this._pixelBuf = new Uint8Array(this._asciiCols * this._asciiRows * 4);
    }

    async init() {
        this.gl = this.canvas.getContext('webgl2', {
            alpha: false,
            antialias: true,
            depth: false,
            premultipliedAlpha: false,
            preserveDrawingBuffer: true,
        });

        if (!this.gl) {
            throw new Error('WebGL 2 not supported');
        }

        const gl = this.gl;

        this.program = await loadShaderProgram(
            gl,
            'shaders/vertex.glsl',
            'shaders/fragment.glsl'
        );

        this.attributes = getAttributeLocations(gl, this.program, ['a_position']);

        this.uniforms = getUniformLocations(gl, this.program, [
            'u_time',
            'u_resolution',
            'u_camera_pos',
            'u_camera_target',
            'u_camera_fov',
            'u_style_id',
            'u_head_radii',
            'u_eye_socket_radius',
            'u_eyeball_radius',
            'u_eye_separation',
            'u_eye_height',
            'u_eye_depth',
            'u_pupil_radius',
            'u_mouth_y',
            'u_mouth_openness',
            'u_mouth_width',
            'u_nose_length',
            'u_eye_socket_smooth',
            'u_eyeball_smooth',
            'u_mouth_smooth',
            'u_nose_smooth',
            'u_blink',
            'u_head_tilt',
            'u_smile',
            'u_eyebrow_raise',
            'u_light_dir',
            'u_ambient',
            'u_diffuse',
            'u_specular',
            'u_specular_power',
            'u_cel_shading',
            'u_cel_bands',
        ]);

        this.createQuad();
    }

    createQuad() {
        const gl = this.gl;
        const positions = new Float32Array([
            -1.0, -1.0,
             1.0, -1.0,
            -1.0,  1.0,
             1.0,  1.0,
        ]);

        this.vao = gl.createVertexArray();
        gl.bindVertexArray(this.vao);

        this.quadBuffer = gl.createBuffer();
        gl.bindBuffer(gl.ARRAY_BUFFER, this.quadBuffer);
        gl.bufferData(gl.ARRAY_BUFFER, positions, gl.STATIC_DRAW);

        gl.enableVertexAttribArray(this.attributes.a_position);
        gl.vertexAttribPointer(this.attributes.a_position, 2, gl.FLOAT, false, 0, 0);

        gl.bindVertexArray(null);
        gl.bindBuffer(gl.ARRAY_BUFFER, null);
    }

    setCharacter(characterName) {
        this.currentCharacter = characterName;
        this.characterGeometry = getCharacterGeometry(characterName);
    }

    setLightingPreset(presetName) {
        const preset = LIGHTING_PRESETS[presetName];
        if (preset) {
            this.lighting = { ...preset };
        }
    }

    updateUniforms(renderWidth, renderHeight) {
        const gl = this.gl;
        const u = this.uniforms;
        const geom = this.characterGeometry;

        if (u.u_time) gl.uniform1f(u.u_time, this.time);
        if (u.u_resolution) gl.uniform2f(u.u_resolution, renderWidth, renderHeight);

        // Camera (starts directly in front at +Z)
        if (this.autoRotate) {
            this.cameraAngle = Math.sin(this.time * this.rotationSpeed * 0.8) * 0.55;
        }

        const camX = Math.sin(this.cameraAngle) * this.cameraDistance;
        const camZ = Math.cos(this.cameraAngle) * this.cameraDistance;
        const breathingOffset = this.animationsEnabled ? this.animationController.getBreathingOffset() : 0;
        const camY = 0.08 + breathingOffset;

        if (u.u_camera_pos) gl.uniform3f(u.u_camera_pos, camX, camY, camZ);
        if (u.u_camera_target) gl.uniform3f(u.u_camera_target, 0.0, 0.0, 0.0);
        // Pass DEGREES — fragment.glsl calls radians(u_camera_fov) once
        if (u.u_camera_fov) gl.uniform1f(u.u_camera_fov, this.cameraFOV);

        // Character geometry
        if (u.u_style_id) gl.uniform1i(u.u_style_id, geom.style_id ?? 0);
        if (u.u_head_radii) gl.uniform3fv(u.u_head_radii, geom.head_radii);
        if (u.u_eye_socket_radius) gl.uniform1f(u.u_eye_socket_radius, geom.eye_socket_radius);
        if (u.u_eyeball_radius) gl.uniform1f(u.u_eyeball_radius, geom.eyeball_radius);
        if (u.u_eye_separation) gl.uniform1f(u.u_eye_separation, geom.eye_separation);
        if (u.u_eye_height) gl.uniform1f(u.u_eye_height, geom.eye_height);
        if (u.u_eye_depth) gl.uniform1f(u.u_eye_depth, geom.eye_depth);
        if (u.u_pupil_radius) gl.uniform1f(u.u_pupil_radius, geom.pupil_radius);

        const idleMouthMovement = this.animationsEnabled ? this.animationController.getMouthIdleMovement() : 0;
        let mouthOpenness = geom.mouth_openness + idleMouthMovement;
        let mouthWidth = geom.mouth_width;

        if (this.liveAudioActive && this.analyser) {
            this.sampleLiveAudio();
            mouthOpenness = Math.max(0.03, this.liveMouthOpen);
            mouthWidth = geom.mouth_width * (0.75 + this.liveMouthWidth * 0.65);
        } else if (this.speechSynthActive) {
            const pulse = Math.max(0.0, Math.sin(this.time * 16.0) * 0.35 + Math.sin(this.time * 9.3) * 0.25 + 0.35);
            this.liveMouthOpen += (pulse * this.speechOpenTarget - this.liveMouthOpen) * 0.35;
            mouthOpenness = Math.max(0.04, this.liveMouthOpen);
        } else if (this.animationsEnabled && this.expressionShowcase) {
            const showcaseTalk = Math.max(0.0, Math.sin(this.time * 4.2) * 0.25 + Math.sin(this.time * 7.5) * 0.12);
            mouthOpenness += showcaseTalk;
        }

        if (u.u_mouth_y) gl.uniform1f(u.u_mouth_y, geom.mouth_y);
        if (u.u_mouth_openness) gl.uniform1f(u.u_mouth_openness, mouthOpenness);
        if (u.u_mouth_width) gl.uniform1f(u.u_mouth_width, mouthWidth);
        if (u.u_nose_length) gl.uniform1f(u.u_nose_length, geom.nose_length);
        if (u.u_eye_socket_smooth) gl.uniform1f(u.u_eye_socket_smooth, geom.eye_socket_smooth);
        if (u.u_eyeball_smooth) gl.uniform1f(u.u_eyeball_smooth, geom.eyeball_smooth);
        if (u.u_mouth_smooth) gl.uniform1f(u.u_mouth_smooth, geom.mouth_smooth);
        if (u.u_nose_smooth) gl.uniform1f(u.u_nose_smooth, geom.nose_smooth);

        // Animations & expressions
        const blink = this.animationsEnabled ? this.animationController.getBlinkAmount() : 0;
        const tilt = this.animationsEnabled ? this.animationController.getHeadTilt() : { x: 0, y: 0, z: 0 };
        const liveSmile = (this.animationsEnabled && this.expressionShowcase)
            ? Math.sin(this.time * 0.7) * 0.85
            : this.smile;
        const liveBrows = (this.animationsEnabled && this.expressionShowcase)
            ? Math.sin(this.time * 0.55 + 0.9) * 0.75
            : this.eyebrowRaise;
        if (u.u_blink) gl.uniform1f(u.u_blink, blink);
        if (u.u_head_tilt) gl.uniform3f(u.u_head_tilt, tilt.x * 2.5, tilt.y * 3.0, tilt.z * 2.0);
        if (u.u_smile) gl.uniform1f(u.u_smile, liveSmile);
        if (u.u_eyebrow_raise) gl.uniform1f(u.u_eyebrow_raise, liveBrows);

        // Lighting (normalized front-top-right light matching Python ASCIIShader)
        if (u.u_light_dir) gl.uniform3f(u.u_light_dir, 0.45, 0.70, 0.85);
        if (u.u_ambient) gl.uniform1f(u.u_ambient, this.lighting.ambient);
        if (u.u_diffuse) gl.uniform1f(u.u_diffuse, this.lighting.diffuse);
        if (u.u_specular) gl.uniform1f(u.u_specular, this.lighting.specular);
        if (u.u_specular_power) gl.uniform1f(u.u_specular_power, this.lighting.specularPower);

        // Cel-shading
        if (u.u_cel_shading) gl.uniform1i(u.u_cel_shading, this.celShading ? 1 : 0);
        if (u.u_cel_bands) gl.uniform1i(u.u_cel_bands, this.celBands);
    }

    render(currentTime) {
        const gl = this.gl;
        const deltaTime = this.lastFrameTime ? (currentTime - this.lastFrameTime) : 16.67;
        this.lastFrameTime = currentTime;
        this.time = currentTime * 0.001;

        this.frameCount++;
        if (this.frameCount % 20 === 0 && deltaTime > 0) {
            this.fps = Math.round(1000 / deltaTime);
        }

        if (this.animationsEnabled) {
            this.animationController.update(deltaTime / 1000);
        }

        gl.useProgram(this.program);
        gl.bindVertexArray(this.vao);

        if (this.asciiMode && this.asciiOverlay) {
            const cols = this._asciiCols;
            const rows = this._asciiRows;
            gl.viewport(0, 0, cols, rows);
            gl.clearColor(0.0, 0.0, 0.0, 1.0);
            gl.clear(gl.COLOR_BUFFER_BIT);

            // Effective physical aspect of monospace grid (~0.5 char width/height)
            this.updateUniforms(cols * 0.55, rows);
            gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);

            gl.readPixels(0, 0, cols, rows, gl.RGBA, gl.UNSIGNED_BYTE, this._pixelBuf);

            let out = '';
            const rampLen = ASCII_RAMP.length - 1;
            for (let y = rows - 1; y >= 0; y--) {
                const rowOffset = y * cols * 4;
                for (let x = 0; x < cols; x++) {
                    const idx = rowOffset + x * 4;
                    const g = this._pixelBuf[idx + 1];
                    if (g <= 14) {
                        out += ' ';
                    } else {
                        const charIdx = Math.min(rampLen, Math.floor((g / 255) * rampLen));
                        out += ASCII_RAMP[charIdx];
                    }
                }
                if (y > 0) out += '\n';
            }
            this.asciiOverlay.textContent = out;
            this.asciiOverlay.style.display = 'block';
            this.canvas.style.display = 'none';
        } else {
            if (this.asciiOverlay) this.asciiOverlay.style.display = 'none';
            this.canvas.style.display = 'block';

            gl.viewport(0, 0, this.canvas.width, this.canvas.height);
            gl.clearColor(0.0, 0.0, 0.0, 1.0);
            gl.clear(gl.COLOR_BUFFER_BIT);
            this.updateUniforms(this.canvas.width, this.canvas.height);
            gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
        }

        gl.bindVertexArray(null);
    }

    resize() {
        const displayWidth = this.canvas.clientWidth || 800;
        const displayHeight = this.canvas.clientHeight || 600;

        if (this.canvas.width !== displayWidth || this.canvas.height !== displayHeight) {
            this.canvas.width = displayWidth;
            this.canvas.height = displayHeight;
        }
    }

    ensureAudioContext() {
        if (!this.audioCtx) {
            const AudioContextCls = window.AudioContext || window.webkitAudioContext;
            this.audioCtx = new AudioContextCls();
            this.analyser = this.audioCtx.createAnalyser();
            this.analyser.fftSize = 512;
            this.analyser.smoothingTimeConstant = 0.55;
            this.timeData = new Float32Array(this.analyser.fftSize);
            this.freqData = new Uint8Array(this.analyser.frequencyBinCount);
        }
        if (this.audioCtx.state === 'suspended') {
            this.audioCtx.resume();
        }
    }

    sampleLiveAudio() {
        this.analyser.getFloatTimeDomainData(this.timeData);
        this.analyser.getByteFrequencyData(this.freqData);

        let sumSq = 0;
        for (let i = 0; i < this.timeData.length; i++) {
            sumSq += this.timeData[i] * this.timeData[i];
        }
        const rms = Math.sqrt(sumSq / this.timeData.length);
        const gated = rms < 0.015 ? 0.0 : Math.min(1.0, (rms - 0.015) * 6.5);
        const targetOpen = Math.pow(gated, 0.72);

        // Spectral brightness (high bins vs low bins -> wide vs round mouth)
        let lowE = 0;
        let highE = 0;
        const split = Math.floor(this.freqData.length * 0.22);
        for (let i = 1; i < this.freqData.length; i++) {
            if (i < split) lowE += this.freqData[i];
            else highE += this.freqData[i];
        }
        const bright = (lowE + highE) > 1 ? Math.min(1.0, highE / (lowE + highE) * 1.8) : 0.5;

        const alphaOpen = targetOpen > this.liveMouthOpen ? 0.55 : 0.30;
        this.liveMouthOpen += (targetOpen - this.liveMouthOpen) * alphaOpen;
        this.liveMouthWidth += (bright - this.liveMouthWidth) * 0.30;
    }

    async playAudioUrlWithLipSync(url) {
        this.ensureAudioContext();
        this.stopActiveAudio();

        const audio = new Audio(url);
        audio.crossOrigin = 'anonymous';
        const src = this.audioCtx.createMediaElementSource(audio);
        src.connect(this.analyser);
        this.analyser.connect(this.audioCtx.destination);

        this.activeAudioEl = audio;
        this.liveAudioActive = true;

        audio.addEventListener('ended', () => {
            this.liveAudioActive = false;
            this.liveMouthOpen = 0.0;
        });
        await audio.play();
    }

    async playBase64AudioWithLipSync(base64Data, mime = 'audio/wav') {
        const binStr = atob(base64Data);
        const bytes = new Uint8Array(binStr.length);
        for (let i = 0; i < binStr.length; i++) {
            bytes[i] = binStr.charCodeAt(i);
        }
        const blob = new Blob([bytes], { type: mime });
        const url = URL.createObjectURL(blob);
        try {
            await this.playAudioUrlWithLipSync(url);
        } finally {
            setTimeout(() => URL.revokeObjectURL(url), 60000);
        }
    }

    stopActiveAudio() {
        if (this.activeAudioEl) {
            this.activeAudioEl.pause();
            this.activeAudioEl = null;
        }
        if (!this.micStream) {
            this.liveAudioActive = false;
            this.liveMouthOpen = 0.0;
        }
    }

    async toggleMicrophone() {
        if (this.micStream) {
            this.micStream.getTracks().forEach((t) => t.stop());
            if (this.micSource) this.micSource.disconnect();
            this.micStream = null;
            this.micSource = null;
            this.liveAudioActive = false;
            this.liveMouthOpen = 0.0;
            return false;
        }
        this.ensureAudioContext();
        this.micStream = await navigator.mediaDevices.getUserMedia({ audio: true });
        this.micSource = this.audioCtx.createMediaStreamSource(this.micStream);
        this.micSource.connect(this.analyser);
        this.liveAudioActive = true;
        return true;
    }

    async speakText(text, backend = null) {
        if (!text || !text.trim()) return;
        // 1. Try local liquid-ascii --serve API first
        try {
            const resp = await fetch('/api/speak', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    text,
                    character: this.currentCharacter,
                    backend: backend || undefined,
                }),
            });
            if (resp.ok) {
                const data = await resp.json();
                if (data.audio_base64) {
                    await this.playBase64AudioWithLipSync(data.audio_base64, data.mime || 'audio/wav');
                    return 'server';
                }
            }
        } catch (_err) {
            // Fall back to browser SpeechSynthesis when opened without --serve
        }

        // 2. Fallback: Browser Web Speech API
        if ('speechSynthesis' in window) {
            window.speechSynthesis.cancel();
            const utter = new SpeechSynthesisUtterance(text);
            utter.onstart = () => {
                this.speechSynthActive = true;
                this.speechOpenTarget = 0.9;
            };
            utter.onboundary = () => {
                this.speechOpenTarget = 1.0;
            };
            utter.onend = () => {
                this.speechSynthActive = false;
                this.speechOpenTarget = 0.0;
                this.liveMouthOpen = 0.0;
            };
            utter.onerror = () => {
                this.speechSynthActive = false;
                this.liveMouthOpen = 0.0;
            };
            window.speechSynthesis.speak(utter);
            return 'browser';
        }
        return 'none';
    }

    connectWebSocket(onStateUpdate) {
        if (!window.location.host) return;
        const proto = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
        try {
            const ws = new WebSocket(`${proto}//${window.location.host}/ws`);
            ws.onmessage = async (event) => {
                try {
                    const msg = JSON.parse(event.data);
                    if (msg.character) {
                        this.setCharacter(msg.character);
                        if (onStateUpdate) onStateUpdate(msg);
                    }
                    if (msg.type === 'state') {
                        if (typeof msg.smile === 'number') this.smile = msg.smile;
                        if (typeof msg.eyebrow_raise === 'number') this.eyebrowRaise = msg.eyebrow_raise;
                    } else if (msg.type === 'speak' && msg.audio_base64) {
                        await this.playBase64AudioWithLipSync(msg.audio_base64, msg.mime || 'audio/wav');
                    }
                } catch (e) {
                    console.warn('WS message error:', e);
                }
            };
        } catch (_e) {
            // Standalone static server without /ws
        }
    }

    getFPS() {
        return this.fps;
    }
}

class UIController {
    constructor(renderer) {
        this.renderer = renderer;
        this.setupEventListeners();
    }

    setupEventListeners() {
        document.getElementById('character').addEventListener('change', (e) => {
            this.renderer.setCharacter(e.target.value);
        });

        const asciiToggle = document.getElementById('asciiMode');
        if (asciiToggle) {
            asciiToggle.addEventListener('change', (e) => {
                this.renderer.asciiMode = e.target.checked;
            });
        }

        const showcaseToggle = document.getElementById('expressionShowcase');
        if (showcaseToggle) {
            showcaseToggle.addEventListener('change', (e) => {
                this.renderer.expressionShowcase = e.target.checked;
            });
        }

        this.setupSlider('smile', (val) => {
            this.renderer.expressionShowcase = false;
            if (showcaseToggle) showcaseToggle.checked = false;
            this.renderer.smile = val;
        });

        this.setupSlider('eyebrowRaise', (val) => {
            this.renderer.expressionShowcase = false;
            if (showcaseToggle) showcaseToggle.checked = false;
            this.renderer.eyebrowRaise = val;
        });

        this.setupSlider('cameraDistance', (val) => {
            this.renderer.cameraDistance = val;
        });

        this.setupSlider('cameraFOV', (val) => {
            this.renderer.cameraFOV = val;
        });

        document.getElementById('lighting').addEventListener('change', (e) => {
            this.renderer.setLightingPreset(e.target.value);
            this.updateLightingSliders();
        });

        this.setupSlider('ambient', (val) => {
            this.renderer.lighting.ambient = val;
        });

        this.setupSlider('diffuse', (val) => {
            this.renderer.lighting.diffuse = val;
        });

        this.setupSlider('specular', (val) => {
            this.renderer.lighting.specular = val;
        });

        this.setupSlider('specularPower', (val) => {
            this.renderer.lighting.specularPower = val;
        });

        document.getElementById('celShading').addEventListener('change', (e) => {
            this.renderer.celShading = e.target.checked;
        });

        this.setupSlider('celBands', (val) => {
            this.renderer.celBands = Math.round(val);
        });

        document.getElementById('idleAnimations').addEventListener('change', (e) => {
            this.renderer.animationsEnabled = e.target.checked;
            this.renderer.animationController.setEnabled(e.target.checked);
        });

        document.getElementById('autoRotate').addEventListener('change', (e) => {
            this.renderer.autoRotate = e.target.checked;
            if (!e.target.checked) this.renderer.cameraAngle = 0;
        });

        this.setupSlider('rotationSpeed', (val) => {
            this.renderer.rotationSpeed = val;
        });

        document.getElementById('resetButton').addEventListener('click', () => {
            this.resetAll();
        });

        // TTS & Lip-Sync controls
        const speakBtn = document.getElementById('speakButton');
        const speakInput = document.getElementById('speakText');
        const ttsStatus = document.getElementById('ttsStatus');
        if (speakBtn && speakInput) {
            speakBtn.addEventListener('click', async () => {
                const text = speakInput.value.trim();
                if (!text) return;
                if (ttsStatus) ttsStatus.textContent = 'Synthesizing...';
                try {
                    const mode = await this.renderer.speakText(text);
                    if (ttsStatus) {
                        ttsStatus.textContent = mode === 'server'
                            ? 'Speaking via --serve TTS + Web Audio lip-sync'
                            : 'Speaking via browser SpeechSynthesis';
                    }
                } catch (err) {
                    if (ttsStatus) ttsStatus.textContent = `TTS error: ${err.message}`;
                }
            });
        }

        const audioFileInput = document.getElementById('audioFileInput');
        if (audioFileInput) {
            audioFileInput.addEventListener('change', async (e) => {
                const file = e.target.files?.[0];
                if (!file) return;
                const url = URL.createObjectURL(file);
                if (ttsStatus) ttsStatus.textContent = `Playing ${file.name} (live lip-sync)`;
                await this.renderer.playAudioUrlWithLipSync(url);
            });
        }

        const micBtn = document.getElementById('micButton');
        if (micBtn) {
            micBtn.addEventListener('click', async () => {
                try {
                    const active = await this.renderer.toggleMicrophone();
                    micBtn.textContent = active ? 'Stop Mic Lip-Sync' : 'Live Mic Lip-Sync';
                    if (ttsStatus) ttsStatus.textContent = active ? 'Listening to microphone...' : 'Mic stopped';
                } catch (err) {
                    if (ttsStatus) ttsStatus.textContent = `Mic error: ${err.message}`;
                }
            });
        }

        // Auto-connect to /ws when served by `liquid-ascii --serve`
        this.renderer.connectWebSocket((msg) => {
            if (msg.character) {
                const sel = document.getElementById('character');
                if (sel) sel.value = msg.character;
            }
        });
    }

    setupSlider(id, callback) {
        const slider = document.getElementById(id);
        if (!slider) return;
        const valueDisplay = document.getElementById(id + 'Value');

        slider.addEventListener('input', (e) => {
            const value = parseFloat(e.target.value);
            callback(value);

            if (valueDisplay) {
                if (id === 'cameraFOV') {
                    valueDisplay.textContent = `${Math.round(value)}°`;
                } else if (id.includes('Power') || id === 'celBands') {
                    valueDisplay.textContent = Math.round(value).toString();
                } else {
                    valueDisplay.textContent = value.toFixed(2);
                }
            }
        });
    }

    updateLightingSliders() {
        const lighting = this.renderer.lighting;
        this.setSliderValue('ambient', lighting.ambient);
        this.setSliderValue('diffuse', lighting.diffuse);
        this.setSliderValue('specular', lighting.specular);
        this.setSliderValue('specularPower', lighting.specularPower);
    }

    setSliderValue(id, value) {
        const slider = document.getElementById(id);
        const valueDisplay = document.getElementById(id + 'Value');
        if (slider) slider.value = value;
        if (valueDisplay) {
            if (id === 'cameraFOV') {
                valueDisplay.textContent = `${Math.round(value)}°`;
            } else if (id.includes('Power') || id === 'celBands') {
                valueDisplay.textContent = Math.round(value).toString();
            } else {
                valueDisplay.textContent = value.toFixed(2);
            }
        }
    }

    resetAll() {
        document.getElementById('character').value = 'default';
        this.renderer.setCharacter('default');

        this.setSliderValue('smile', 0.0);
        this.renderer.smile = 0.0;

        this.setSliderValue('eyebrowRaise', 0.0);
        this.renderer.eyebrowRaise = 0.0;

        this.setSliderValue('cameraDistance', 3.8);
        this.renderer.cameraDistance = 3.8;

        this.setSliderValue('cameraFOV', 48);
        this.renderer.cameraFOV = 48;

        document.getElementById('lighting').value = 'default';
        this.renderer.setLightingPreset('default');
        this.updateLightingSliders();

        document.getElementById('celShading').checked = false;
        this.renderer.celShading = false;

        this.setSliderValue('celBands', 3);
        this.renderer.celBands = 3;

        const asciiToggle = document.getElementById('asciiMode');
        if (asciiToggle) {
            asciiToggle.checked = true;
            this.renderer.asciiMode = true;
        }

        document.getElementById('idleAnimations').checked = true;
        this.renderer.animationsEnabled = true;
        this.renderer.animationController.setEnabled(true);
        this.renderer.animationController.reset();

        document.getElementById('autoRotate').checked = false;
        this.renderer.autoRotate = false;

        this.setSliderValue('rotationSpeed', 0.5);
        this.renderer.rotationSpeed = 0.5;
        this.renderer.cameraAngle = 0;
    }
}

async function main() {
    try {
        const canvas = document.getElementById('glCanvas');
        const asciiOverlay = document.getElementById('asciiOutput');
        if (!canvas) {
            throw new Error('Canvas element not found');
        }

        const renderer = new LiquidASCIIRenderer(canvas, asciiOverlay);
        await renderer.init();

        new UIController(renderer);
        const fpsElement = document.getElementById('fps');

        function renderLoop(currentTime) {
            renderer.resize();
            renderer.render(currentTime);
            if (fpsElement) {
                fpsElement.textContent = `FPS: ${renderer.getFPS()}`;
            }
            requestAnimationFrame(renderLoop);
        }

        requestAnimationFrame(renderLoop);
    } catch (error) {
        console.error('Failed to start renderer:', error);
        alert(`Failed to initialize WebGL renderer:\n\n${error.message}\n\nPlease check the browser console for details.`);
    }
}

if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', main);
} else {
    main();
}
