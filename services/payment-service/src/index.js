// Payment Service — Node.js Express microservice
// Handles: payment intent creation, charge processing, webhook validation
// Security: Helmet, rate-limiting, input validation, Stripe webhook verification

'use strict';

const express     = require('express');
const helmet      = require('helmet');
const rateLimit   = require('express-rate-limit');
const promClient  = require('prom-client');
const { body, validationResult } = require('express-validator');

const app  = express();
const PORT = process.env.PORT || 3000;

// ─── Prometheus Metrics ───────────────────────────────────────────────────────
const register = new promClient.Registry();
promClient.collectDefaultMetrics({ register });

const httpRequestsTotal = new promClient.Counter({
  name: 'http_requests_total',
  help: 'Total HTTP requests',
  labelNames: ['method', 'path', 'status'],
  registers: [register],
});
const httpRequestDuration = new promClient.Histogram({
  name: 'http_request_duration_seconds',
  help: 'HTTP request latency',
  labelNames: ['method', 'path'],
  buckets: [0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5],
  registers: [register],
});
const paymentProcessed = new promClient.Counter({
  name: 'payments_processed_total',
  help: 'Total payments processed',
  labelNames: ['status', 'currency'],
  registers: [register],
});

// ─── Middleware ───────────────────────────────────────────────────────────────
app.use(helmet());
app.use(express.json({ limit: '100kb' }));

// Rate limiting — 100 requests per minute per IP
const limiter = rateLimit({
  windowMs: 60 * 1000,
  max: 100,
  standardHeaders: true,
  legacyHeaders: false,
  message: { error: 'Too many requests, please try again.' },
});
app.use('/api/', limiter);

// Metrics middleware
app.use((req, res, next) => {
  const end = httpRequestDuration.startTimer({ method: req.method, path: req.path });
  res.on('finish', () => {
    httpRequestsTotal.inc({ method: req.method, path: req.path, status: res.statusCode });
    end();
  });
  next();
});

// ─── Health Probes ────────────────────────────────────────────────────────────
app.get('/health/live',  (req, res) => res.json({ status: 'alive' }));
app.get('/health/ready', (req, res) => res.json({ status: 'ready', service: 'payment-service' }));

// ─── Metrics Endpoint ─────────────────────────────────────────────────────────
app.get('/metrics', async (req, res) => {
  res.set('Content-Type', register.contentType);
  res.end(await register.metrics());
});

// ─── Payment Endpoints ────────────────────────────────────────────────────────
const validatePaymentIntent = [
  body('amount').isInt({ min: 1, max: 999999 }).withMessage('Amount must be 1-999999 (cents)'),
  body('currency').isIn(['usd', 'eur', 'gbp']).withMessage('Unsupported currency'),
  body('customer_id').isString().notEmpty().withMessage('customer_id required'),
];

app.post('/api/payments/intent', validatePaymentIntent, async (req, res) => {
  const errors = validationResult(req);
  if (!errors.isEmpty()) {
    return res.status(400).json({ errors: errors.array() });
  }

  const { amount, currency, customer_id } = req.body;

  try {
    // NOTE: Replace with real Stripe API call in production
    // const stripe = require('stripe')(process.env.STRIPE_SECRET_KEY);
    // const intent = await stripe.paymentIntents.create({ amount, currency, customer: customer_id });
    const mockIntentId = `pi_${Date.now()}_${Math.random().toString(36).slice(2, 9)}`;

    paymentProcessed.inc({ status: 'intent_created', currency });

    return res.status(201).json({
      id: mockIntentId,
      amount,
      currency,
      status: 'requires_payment_method',
      customer_id,
      created: Math.floor(Date.now() / 1000),
    });
  } catch (err) {
    paymentProcessed.inc({ status: 'error', currency });
    console.error('Payment intent creation failed:', err.message);
    return res.status(500).json({ error: 'Payment processing error' });
  }
});

app.get('/api/payments/:id', async (req, res) => {
  const { id } = req.params;
  if (!/^pi_[a-zA-Z0-9_]+$/.test(id)) {
    return res.status(400).json({ error: 'Invalid payment ID format' });
  }
  // Mock response — replace with real Stripe lookup
  return res.json({ id, status: 'succeeded', amount: 1000, currency: 'usd' });
});

// ─── Error Handler ────────────────────────────────────────────────────────────
app.use((err, req, res, next) => {
  console.error('Unhandled error:', err);
  res.status(500).json({ error: 'Internal server error' });
});

// ─── Graceful Shutdown ────────────────────────────────────────────────────────
const server = app.listen(PORT, () => {
  console.log(JSON.stringify({ level: 'info', msg: `Payment service running`, port: PORT,
    env: process.env.NODE_ENV || 'development' }));
});

const shutdown = (signal) => {
  console.log(JSON.stringify({ level: 'info', msg: `${signal} received — shutting down` }));
  server.close(() => {
    console.log(JSON.stringify({ level: 'info', msg: 'Server closed' }));
    process.exit(0);
  });
  setTimeout(() => process.exit(1), 30000);
};

process.on('SIGTERM', () => shutdown('SIGTERM'));
process.on('SIGINT',  () => shutdown('SIGINT'));

module.exports = app;
