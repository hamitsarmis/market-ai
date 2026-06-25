// Overwritten at container start (nginx) from API_BASE_URL / WS_URL env vars.
// In dev this stays the empty default and Vite's import.meta.env is used instead.
window.__ENV__ = window.__ENV__ || {};
