import js from "@eslint/js";

export default [
  js.configs.recommended,
  {
    files: ["ui/**/*.js"],
    languageOptions: {
      ecmaVersion: 2021,
      sourceType: "module",
      globals: {
        window: "readonly",
        addEventListener: "readonly",
        location: "readonly",
        URL: "readonly",
        URLSearchParams: "readonly",
        document: "readonly",
        console: "readonly",
        fetch: "readonly",
        setTimeout: "readonly",
        clearTimeout: "readonly",
        performance: "readonly",
        DOMParser: "readonly",
        requestAnimationFrame: "readonly",
        cancelAnimationFrame: "readonly",
        navigator: "readonly",
        localStorage: "readonly",
        sessionStorage: "readonly",
        TextDecoder: "readonly",
        TextEncoder: "readonly",
        Event: "readonly",
        CustomEvent: "readonly",
      },
    },
    rules: {
      "no-unused-vars": "warn",
      "no-undef": "error",
    },
  },
  {
    files: ["ui/app.js"],
    languageOptions: {
      globals: {
        synth: "readonly",
        RadarSweep: "readonly",
        radarInstances: "readonly",
        signalRadar: "readonly",
        loadLivePulse: "readonly",
      },
    },
  },
  {
    files: ["ui/modules/*.js"],
    languageOptions: {
      ecmaVersion: 2021,
      sourceType: "script",
    },
    rules: {
      "no-unused-vars": ["warn", { vars: "local" }],
    },
  },
  {
    files: ["playwright.config.js", "tests/frontend/**/*.js"],
    languageOptions: {
      ecmaVersion: 2022,
      sourceType: "module",
      globals: {
        process: "readonly",
        window: "readonly",
        document: "readonly",
        getComputedStyle: "readonly",
        CanvasRenderingContext2D: "readonly",
        CustomEvent: "readonly",
      },
    },
  },
];
