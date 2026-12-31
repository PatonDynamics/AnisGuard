// AnisGuard UI Module: Web Audio Hardware Synthesizer (extracted from ui/app.js)

// Audio Synthesizer Class using Web Audio API for zero-dependency physical sound FX
class HardwareSynth {
  constructor() {
    this.ctx = null;
    this.enabled = true;
  }

  init() {
    if (!this.ctx) {
      this.ctx = new (window.AudioContext || window.webkitAudioContext)();
    }
  }

  playClick() {
    if (!this.enabled) return;
    this.init();

    // High frequency transient
    let osc = this.ctx.createOscillator();
    let gain = this.ctx.createGain();

    osc.connect(gain);
    gain.connect(this.ctx.destination);

    osc.type = "triangle";
    osc.frequency.setValueAtTime(1000, this.ctx.currentTime);
    osc.frequency.exponentialRampToValueAtTime(
      100,
      this.ctx.currentTime + 0.05,
    );

    gain.gain.setValueAtTime(0.15, this.ctx.currentTime);
    gain.gain.exponentialRampToValueAtTime(0.01, this.ctx.currentTime + 0.05);

    osc.start();
    osc.stop(this.ctx.currentTime + 0.06);
  }

  playThud() {
    if (!this.enabled) return;
    this.init();

    // Lower physical mechanical thud
    let osc = this.ctx.createOscillator();
    let gain = this.ctx.createGain();

    osc.connect(gain);
    gain.connect(this.ctx.destination);

    osc.type = "sine";
    osc.frequency.setValueAtTime(150, this.ctx.currentTime);
    osc.frequency.exponentialRampToValueAtTime(20, this.ctx.currentTime + 0.15);

    gain.gain.setValueAtTime(0.4, this.ctx.currentTime);
    gain.gain.exponentialRampToValueAtTime(0.01, this.ctx.currentTime + 0.15);

    osc.start();
    osc.stop(this.ctx.currentTime + 0.16);
  }

  playFlipping() {
    if (!this.enabled) return;
    this.init();

    // Dual tick sound for glass cover opening
    this.playClick();
    setTimeout(() => this.playClick(), 60);
  }

  playBootSound() {
    if (!this.enabled) return;
    this.init();

    let now = this.ctx.currentTime;

    // Frequency sweep up
    let osc1 = this.ctx.createOscillator();
    let osc2 = this.ctx.createOscillator();
    let gain = this.ctx.createGain();

    osc1.connect(gain);
    osc2.connect(gain);
    gain.connect(this.ctx.destination);

    osc1.type = "sine";
    osc1.frequency.setValueAtTime(220, now);
    osc1.frequency.exponentialRampToValueAtTime(880, now + 0.6);

    osc2.type = "triangle";
    osc2.frequency.setValueAtTime(224, now);
    osc2.frequency.exponentialRampToValueAtTime(882, now + 0.6);

    gain.gain.setValueAtTime(0.01, now);
    gain.gain.linearRampToValueAtTime(0.12, now + 0.1);
    gain.gain.exponentialRampToValueAtTime(0.01, now + 0.6);

    osc1.start();
    osc2.start();

    osc1.stop(now + 0.65);
    osc2.stop(now + 0.65);
  }

  // ── FORT KNOX VOICE BANK ─────────────────────────────────────

  // Filtered white-noise burst: the metallic "texture" behind clanks.
  noiseBurst(duration, filterFreq, gainVal, filterType = "lowpass") {
    const len = Math.max(1, Math.floor(this.ctx.sampleRate * duration));
    const buf = this.ctx.createBuffer(1, len, this.ctx.sampleRate);
    const data = buf.getChannelData(0);
    for (let i = 0; i < len; i++) data[i] = Math.random() * 2 - 1;

    const src = this.ctx.createBufferSource();
    src.buffer = buf;
    const filter = this.ctx.createBiquadFilter();
    filter.type = filterType;
    filter.frequency.setValueAtTime(filterFreq, this.ctx.currentTime);
    const gain = this.ctx.createGain();
    gain.gain.setValueAtTime(gainVal, this.ctx.currentTime);
    gain.gain.exponentialRampToValueAtTime(
      0.001,
      this.ctx.currentTime + duration,
    );

    src.connect(filter);
    filter.connect(gain);
    gain.connect(this.ctx.destination);
    src.start();
    src.stop(this.ctx.currentTime + duration);
  }

  // Barely-audible tick when the cursor lands on a control.
  playHoverTick() {
    if (!this.enabled) return;
    const now = performance.now();
    if (this._lastHover && now - this._lastHover < 70) return; // anti-machine-gun
    this._lastHover = now;
    this.init();

    const osc = this.ctx.createOscillator();
    const gain = this.ctx.createGain();
    osc.connect(gain);
    gain.connect(this.ctx.destination);
    osc.type = "square";
    osc.frequency.setValueAtTime(1600, this.ctx.currentTime);
    gain.gain.setValueAtTime(0.02, this.ctx.currentTime);
    gain.gain.exponentialRampToValueAtTime(0.001, this.ctx.currentTime + 0.015);
    osc.start();
    osc.stop(this.ctx.currentTime + 0.02);
  }

  // Spring-loaded switch snap for every toggle.
  playToggleSnap() {
    if (!this.enabled) return;
    this.init();
    this.playClick();
    this.noiseBurst(0.03, 3200, 0.06, "highpass");
  }

  // Two-stage steel latch for opening/closing feature cards.
  playMetalLatch() {
    if (!this.enabled) return;
    this.init();

    const osc = this.ctx.createOscillator();
    const gain = this.ctx.createGain();
    osc.connect(gain);
    gain.connect(this.ctx.destination);
    osc.type = "square";
    osc.frequency.setValueAtTime(90, this.ctx.currentTime);
    gain.gain.setValueAtTime(0.09, this.ctx.currentTime);
    gain.gain.exponentialRampToValueAtTime(0.001, this.ctx.currentTime + 0.05);
    osc.start();
    osc.stop(this.ctx.currentTime + 0.05);

    this.noiseBurst(0.04, 2200, 0.05, "bandpass");
    setTimeout(() => this.playClick(), 55);
  }

  // Vault-door slam: sub-bass drop + steel ring. Fired on DEPLOY.
  playVaultSlam() {
    if (!this.enabled) return;
    this.init();
    const now = this.ctx.currentTime;

    // Sub-bass body of the door
    const sub = this.ctx.createOscillator();
    const subGain = this.ctx.createGain();
    sub.connect(subGain);
    subGain.connect(this.ctx.destination);
    sub.type = "sine";
    sub.frequency.setValueAtTime(90, now);
    sub.frequency.exponentialRampToValueAtTime(28, now + 0.4);
    subGain.gain.setValueAtTime(0.5, now);
    subGain.gain.exponentialRampToValueAtTime(0.001, now + 0.45);
    sub.start();
    sub.stop(now + 0.5);

    // Impact texture
    this.noiseBurst(0.18, 420, 0.22);

    // Lingering metallic ring (detuned partials)
    [523, 787].forEach((freq, i) => {
      const ring = this.ctx.createOscillator();
      const ringGain = this.ctx.createGain();
      ring.connect(ringGain);
      ringGain.connect(this.ctx.destination);
      ring.type = "triangle";
      ring.frequency.setValueAtTime(freq, now + 0.03);
      ringGain.gain.setValueAtTime(0.05 - i * 0.015, now + 0.03);
      ringGain.gain.exponentialRampToValueAtTime(0.001, now + 0.6);
      ring.start(now + 0.03);
      ring.stop(now + 0.65);
    });
  }

  // Servo motor whir for the VS Code optimizer.
  playServoWhir() {
    if (!this.enabled) return;
    this.init();
    const now = this.ctx.currentTime;

    const osc = this.ctx.createOscillator();
    const gain = this.ctx.createGain();
    osc.connect(gain);
    gain.connect(this.ctx.destination);
    osc.type = "sawtooth";
    osc.frequency.setValueAtTime(160, now);
    osc.frequency.linearRampToValueAtTime(420, now + 0.18);
    osc.frequency.linearRampToValueAtTime(240, now + 0.34);
    gain.gain.setValueAtTime(0.045, now);
    gain.gain.exponentialRampToValueAtTime(0.001, now + 0.38);
    osc.start();
    osc.stop(now + 0.4);

    this.noiseBurst(0.3, 900, 0.03, "bandpass");
  }

  // Klaxon for the panic reset — two urgent blasts.
  playAlarmKlaxon() {
    if (!this.enabled) return;
    this.init();
    const now = this.ctx.currentTime;

    [0, 0.24].forEach((offset) => {
      const osc = this.ctx.createOscillator();
      const gain = this.ctx.createGain();
      osc.connect(gain);
      gain.connect(this.ctx.destination);
      osc.type = "square";
      osc.frequency.setValueAtTime(440, now + offset);
      osc.frequency.linearRampToValueAtTime(330, now + offset + 0.18);
      gain.gain.setValueAtTime(0.09, now + offset);
      gain.gain.exponentialRampToValueAtTime(0.001, now + offset + 0.2);
      osc.start(now + offset);
      osc.stop(now + offset + 0.22);
    });
  }

  // Rising two-note chime when an operation completes successfully.
  playSuccessChime() {
    if (!this.enabled) return;
    this.init();
    const now = this.ctx.currentTime;

    [659.25, 987.77].forEach((freq, i) => {
      const osc = this.ctx.createOscillator();
      const gain = this.ctx.createGain();
      osc.connect(gain);
      gain.connect(this.ctx.destination);
      osc.type = "sine";
      osc.frequency.setValueAtTime(freq, now + i * 0.12);
      gain.gain.setValueAtTime(0.001, now + i * 0.12);
      gain.gain.linearRampToValueAtTime(0.1, now + i * 0.12 + 0.03);
      gain.gain.exponentialRampToValueAtTime(0.001, now + i * 0.12 + 0.45);
      osc.start(now + i * 0.12);
      osc.stop(now + i * 0.12 + 0.5);
    });
  }
}

const synth = new HardwareSynth();
