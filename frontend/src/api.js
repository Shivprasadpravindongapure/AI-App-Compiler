import axios from 'axios';

const BASE_URL = import.meta.env.VITE_API_URL || 'http://localhost:8000';

const client = axios.create({
  baseURL: BASE_URL,
  timeout: 180_000,
  headers: { 'Content-Type': 'application/json' },
});

/**
 * POST /generate
 * Run the full 7-stage pipeline on a natural-language prompt.
 * @param {string} prompt
 * @returns {Promise<object>}
 */
export async function generateApp(prompt) {
  try {
    const { data } = await client.post('/generate', { prompt });
    return data;
  } catch (err) {
    throw new Error(
      err.response?.data?.detail ||
      err.response?.data?.message ||
      err.message ||
      'Request failed'
    );
  }
}

/**
 * POST /validate  (standalone validation)
 * @param {object} config  AppConfig JSON
 */
export async function validateConfig(config) {
  try {
    const { data } = await client.post('/validate', config);
    return data;
  } catch (err) {
    throw new Error(err.response?.data?.detail || err.message || 'Validation failed');
  }
}

/**
 * POST /simulate  (standalone simulation)
 * @param {object} config  AppConfig JSON
 */
export async function simulateConfig(config) {
  try {
    const { data } = await client.post('/simulate', config);
    return data;
  } catch (err) {
    throw new Error(err.response?.data?.detail || err.message || 'Simulation failed');
  }
}

/**
 * GET /metrics
 * Returns aggregated pipeline metrics from SQLite.
 */
export async function fetchMetrics() {
  try {
    const { data } = await client.get('/metrics');
    return data;
  } catch (err) {
    throw new Error(err.response?.data?.detail || err.message || 'Failed to fetch metrics');
  }
}

/**
 * GET /health
 */
export async function checkHealth() {
  try {
    const { data } = await client.get('/health');
    return data;
  } catch (err) {
    throw new Error(err.message || 'Health check failed');
  }
}
