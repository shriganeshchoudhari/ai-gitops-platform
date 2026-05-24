import React, { useState, useEffect } from 'react';
import axios from 'axios';
import { DesignTokens } from '../.gemini/skills/design_tokens';

// Standard fallback mock data for offline mode / external testing
const MOCK_SERVICES = [
  { name: 'frontend', namespace: 'default', status: 'healthy', replicas: 3, readyReplicas: 3, type: 'React' },
  { name: 'auth-service', namespace: 'default', status: 'healthy', replicas: 3, readyReplicas: 3, type: 'Go' },
  { name: 'payment-service', namespace: 'default', status: 'warning', replicas: 3, readyReplicas: 2, type: 'Node.js' },
  { name: 'notification-service', namespace: 'default', status: 'healthy', replicas: 2, readyReplicas: 2, type: 'Python' },
  { name: 'aiops-engine', namespace: 'aiops', status: 'healthy', replicas: 1, readyReplicas: 1, type: 'Python FastAPI' },
];

const MOCK_REMEDIATION_HISTORY = [
  {
    request_id: 'auto-remed-101',
    action: 'rollback_deployment',
    status: 'success',
    message: 'Rolled back payment-service to previous stable tag (v1.2.3)',
    executed_at: new Date(Date.now() - 1000 * 60 * 12).toISOString(),
    duration_ms: 2450,
    kubernetes_resources_affected: ['deployment/payment-service'],
    rollback_available: false,
  },
  {
    request_id: 'auto-remed-102',
    action: 'quarantine_pod',
    status: 'success',
    message: 'Quarantined suspicious pod payment-service-abc987 with deny-all NetworkPolicy.',
    executed_at: new Date(Date.now() - 1000 * 60 * 45).toISOString(),
    duration_ms: 1890,
    kubernetes_resources_affected: ['pod/payment-service-abc987'],
    rollback_available: false,
  },
];

const MOCK_SIMILAR_INCIDENTS = [
  {
    incident_id: 'inc-99281',
    similarity: 0.895,
    summary: 'Payment service failed to connect to database. CPU usage spiked to 100% due to retry storm.',
    metadata: { service: 'payment-service', type: 'resource_exhaustion', severity: 'high' }
  },
  {
    incident_id: 'inc-99232',
    similarity: 0.762,
    summary: 'Auth service threw OOM during burst transaction payload size check.',
    metadata: { service: 'auth-service', type: 'oom_kill', severity: 'critical' }
  }
];

function App() {
  const [activeTab, setActiveTab] = useState('remediation');
  const [services, setServices] = useState(MOCK_SERVICES);
  const [remediations, setRemediations] = useState(MOCK_REMEDIATION_HISTORY);
  const [searchQuery, setSearchQuery] = useState('');
  const [searchResults, setSearchResults] = useState([]);
  const [incidentTitle, setIncidentTitle] = useState('');
  const [selectedService, setSelectedService] = useState('payment-service');
  const [selectedIncidentType, setSelectedIncidentType] = useState('crash_loop');
  const [apiOnline, setApiOnline] = useState(false);
  const [loading, setLoading] = useState(false);
  const [actionMessage, setActionMessage] = useState('');

  // Auto-detect if AIOps API is online and fetch actual data
  const apiBase = process.env.REACT_APP_AIOPS_URL || 'http://localhost:8000';

  useEffect(() => {
    checkApiStatus();
    const interval = setInterval(checkApiStatus, 15000);
    return () => clearInterval(interval);
  }, []);

  const checkApiStatus = async () => {
    try {
      const resp = await axios.get(`${apiBase}/`);
      if (resp.status === 200) {
        setApiOnline(true);
        fetchData();
      } else {
        setApiOnline(false);
      }
    } catch {
      setApiOnline(false);
    }
  };

  const fetchData = async () => {
    try {
      const histResp = await axios.get(`${apiBase}/api/v1/remediation/history`);
      if (histResp.data && Array.isArray(histResp.data)) {
        // Merge real history with mocks to show a rich feed
        setRemediations([...histResp.data, ...MOCK_REMEDIATION_HISTORY]);
      }
    } catch (err) {
      console.warn('Failed to fetch from API, falling back to mocks:', err);
    }
  };

  const handleCreateIncident = async (e) => {
    e.preventDefault();
    if (!incidentTitle.trim()) return;

    setLoading(true);
    setActionMessage('');

    const payload = {
      title: incidentTitle,
      severity: 'high',
      incident_type: selectedIncidentType,
      service: selectedService,
      namespace: 'default',
      raw_context: {
        timestamp: new Date().toISOString(),
        metrics: { cpu_usage: 0.95, memory_bytes: 858993459 },
      }
    };

    try {
      if (apiOnline) {
        await axios.post(`${apiBase}/api/v1/incidents/`, payload);
        setActionMessage('✅ Incident reported to AIOps engine! Analysis initiated in background.');
      } else {
        // Simulate local response
        const newRemed = {
          request_id: `auto-remed-${Date.now().toString().slice(-3)}`,
          action: selectedIncidentType === 'crash_loop' ? 'rollback_deployment' : 'increase_resource_limits',
          status: 'success',
          message: `Simulated Fix: Managed incident "${incidentTitle}" on ${selectedService}. Triggers auto action.`,
          executed_at: new Date().toISOString(),
          duration_ms: 1200,
          kubernetes_resources_affected: [`deployment/${selectedService}`],
          rollback_available: true,
        };
        setRemediations([newRemed, ...remediations]);
        setActionMessage('✅ Offline Mock Mode: Incident processed & self-healing simulated successfully.');
      }
      setIncidentTitle('');
    } catch (err) {
      setActionMessage(`❌ Error: ${err.message}`);
    } finally {
      setLoading(false);
    }
  };

  const handleSearch = async (e) => {
    e.preventDefault();
    if (!searchQuery.trim()) return;

    setLoading(true);
    try {
      if (apiOnline) {
        const resp = await axios.get(`${apiBase}/api/v1/analysis/similar-incidents`, {
          params: { query: searchQuery, limit: 3 }
        });
        if (resp.data && resp.data.similar_incidents) {
          setSearchResults(resp.data.similar_incidents);
        } else {
          setSearchResults([]);
        }
      } else {
        // Simulate VDB search locally
        setSearchResults(MOCK_SIMILAR_INCIDENTS);
      }
    } catch (err) {
      console.error(err);
      setSearchResults([]);
    } finally {
      setLoading(false);
    }
  };

  const handleTriggerRemediation = async (action, service) => {
    setLoading(true);
    setActionMessage('');
    const payload = {
      action: action,
      target_service: service,
      target_namespace: 'default',
      parameters: { initiated_by: 'frontend-console' },
      dry_run: false,
      initiated_by: 'frontend-console'
    };

    try {
      if (apiOnline) {
        const resp = await axios.post(`${apiBase}/api/v1/remediation/`, payload);
        setActionMessage(`✅ Remediation ${action} queued! Request ID: ${resp.data.request_id}`);
        fetchData();
      } else {
        const newRemed = {
          request_id: `auto-${Date.now().toString().slice(-4)}`,
          action: action,
          status: 'success',
          message: `Manual force action [${action}] succeeded on ${service}.`,
          executed_at: new Date().toISOString(),
          duration_ms: 700,
          kubernetes_resources_affected: [`deployment/${service}`],
          rollback_available: false,
        };
        setRemediations([newRemed, ...remediations]);
        setActionMessage(`✅ Offline Mock Mode: Successfully force-triggered ${action} on ${service}.`);
      }
    } catch (err) {
      setActionMessage(`❌ Remediation trigger failed: ${err.message}`);
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="portal-container" style={{ fontFamily: DesignTokens.typography.fontFamily }}>
      {/* Header */}
      <header className="portal-header">
        <div className="logo-section">
          <div className="logo-icon">A</div>
          <div>
            <h1 className="logo-text">AI GitOps Platform</h1>
            <p style={{ fontSize: '0.75rem', color: 'var(--color-text-muted)', fontWeight: 500 }}>
              Autonomous Self-Healing Operator
            </p>
          </div>
        </div>

        {/* Navigation tabs */}
        <nav className="nav-tabs">
          <button 
            className={`tab-btn ${activeTab === 'remediation' ? 'active' : ''}`}
            onClick={() => setActiveTab('remediation')}
          >
            Remediation & Health
          </button>
          <button 
            className={`tab-btn ${activeTab === 'search' ? 'active' : ''}`}
            onClick={() => setActiveTab('search')}
          >
            Vector Store Search
          </button>
          <button 
            className={`tab-btn ${activeTab === 'trigger' ? 'active' : ''}`}
            onClick={() => setActiveTab('trigger')}
          >
            Trigger Failures
          </button>
        </nav>

        {/* API online status */}
        <div className="status-indicator">
          <div className="pulse-dot" style={{ backgroundColor: apiOnline ? 'var(--color-success)' : 'var(--color-warning)' }}></div>
          <span>AIOps Engine: {apiOnline ? 'ONLINE' : 'MOCK MODE'}</span>
        </div>
      </header>

      {/* Main Container */}
      <main className="portal-main">
        {actionMessage && (
          <div style={{
            padding: '1rem',
            marginBottom: '1.5rem',
            borderRadius: '8px',
            backgroundColor: 'rgba(255, 255, 255, 0.03)',
            border: '1px solid var(--color-border)',
            fontSize: '0.9rem',
            fontWeight: 500,
            display: 'flex',
            justifyContent: 'between',
            alignItems: 'center'
          }}>
            <span>{actionMessage}</span>
            <button onClick={() => setActionMessage('')} style={{ background: 'none', border: 'none', color: 'white', cursor: 'pointer', opacity: 0.6 }}>×</button>
          </div>
        )}

        {/* Tab 1: Remediation & Health */}
        {activeTab === 'remediation' && (
          <div className="dashboard-grid">
            
            {/* Left Column: Service Health */}
            <div className="card metric-col-6">
              <div className="card-header-group">
                <h2 className="card-title">🖥️ Service Topology Health</h2>
                <span style={{ fontSize: '0.8rem', color: 'var(--color-text-muted)' }}>Kubernetes Namespaces</span>
              </div>
              <div className="service-health-list">
                {services.map(svc => (
                  <div key={svc.name} className="service-health-item">
                    <div className="service-info">
                      <div style={{
                        width: '8px',
                        height: '8px',
                        borderRadius: '50%',
                        backgroundColor: svc.status === 'healthy' ? 'var(--color-success)' : 'var(--color-warning)'
                      }}></div>
                      <div>
                        <span className="service-name">{svc.name}</span>
                        <span style={{ fontSize: '0.75rem', display: 'block', color: 'var(--color-text-muted)' }}>
                          Namespace: {svc.namespace} | Type: {svc.type}
                        </span>
                      </div>
                    </div>
                    <div style={{ display: 'flex', alignItems: 'center', gap: '1rem' }}>
                      <span className={`service-badge ${svc.status === 'healthy' ? 'badge-success' : 'badge-warning'}`}>
                        Replicas: {svc.readyReplicas}/{svc.replicas}
                      </span>
                      <button 
                        className="btn" 
                        style={{ padding: '0.25rem 0.6rem', fontSize: '0.75rem' }}
                        onClick={() => handleTriggerRemediation('restart_pod', svc.name)}
                        disabled={loading}
                      >
                        Restart
                      </button>
                    </div>
                  </div>
                ))}
              </div>
            </div>

            {/* Right Column: Remediation Log */}
            <div className="card metric-col-6">
              <div className="card-header-group">
                <h2 className="card-title">🤖 Self-Healing Auto Actions</h2>
                <span className="service-badge badge-primary">Remediation Log</span>
              </div>
              <div className="incident-feed">
                {remediations.map(rem => (
                  <div key={rem.request_id} className={`incident-item ${rem.status === 'success' ? 'success' : 'critical'}`}>
                    <div className="incident-header">
                      <span>ID: {rem.request_id}</span>
                      <span>{new Date(rem.executed_at).toLocaleTimeString()}</span>
                    </div>
                    <div className="incident-body">
                      [{rem.action.toUpperCase()}] {rem.message}
                    </div>
                    <div className="incident-meta">
                      Duration: {rem.duration_ms}ms | Resources: {rem.kubernetes_resources_affected.join(', ')}
                    </div>
                  </div>
                ))}
              </div>
            </div>

          </div>
        )}

        {/* Tab 2: Vector Store Semantic Search */}
        {activeTab === 'search' && (
          <div className="card metric-col-12">
            <div className="card-header-group">
              <h2 className="card-title">🔍 ChromaDB Semantic Vector Memory</h2>
              <span className="service-badge badge-primary">Embeddings-Powered</span>
            </div>
            <div className="search-container">
              <p style={{ fontSize: '0.9rem', color: 'var(--color-text-muted)', marginBottom: '0.5rem' }}>
                Query the vector store database to retrieve semantically similar historical outages, diagnostics, and relevant recovery runbooks.
              </p>
              <form onSubmit={handleSearch} className="search-bar-row">
                <input 
                  type="text" 
                  className="input-field" 
                  placeholder="Enter diagnostic symptom (e.g. Memory leak causing crash loop backoff, Stripe token rejection, alert OOM)..."
                  value={searchQuery}
                  onChange={e => setSearchQuery(e.target.value)}
                />
                <button type="submit" className="btn btn-primary" disabled={loading}>
                  {loading ? 'Searching...' : 'Retrieve Memory'}
                </button>
              </form>

              <div className="search-results">
                {searchResults.length > 0 ? (
                  searchResults.map((result, idx) => (
                    <div key={idx} className="result-card">
                      <div className="result-header">
                        <span style={{ fontWeight: 700, fontSize: '0.95rem' }}>
                          Incident ID: {result.incident_id || `runbook-${idx}`}
                        </span>
                        <span className="relevance-score">
                          Match Similarity: {(result.similarity * 100).toFixed(1)}%
                        </span>
                      </div>
                      <p style={{ fontSize: '0.9rem', color: 'var(--color-text)' }}>
                        {result.summary}
                      </p>
                      <div style={{ display: 'flex', gap: '0.5rem', marginTop: '0.25rem' }}>
                        {result.metadata && Object.entries(result.metadata).map(([key, val]) => (
                          <span key={key} className="service-badge badge-primary" style={{ fontSize: '0.75rem' }}>
                            {key}: {val}
                          </span>
                        ))}
                      </div>
                    </div>
                  ))
                ) : (
                  <div style={{ textAlign: 'center', padding: '2rem', color: 'var(--color-text-muted)', border: '1px dashed var(--color-border)', borderRadius: '8px' }}>
                    No vector search executed yet. Enter symptoms above to pull context.
                  </div>
                )}
              </div>
            </div>
          </div>
        )}

        {/* Tab 3: Mock Incident Chaos Trigger */}
        {activeTab === 'trigger' && (
          <div className="card metric-col-12">
            <div className="card-header-group">
              <h2 className="card-title">💥 Simulate Platform Failures</h2>
              <span className="service-badge badge-danger">Chaos Injector</span>
            </div>
            <form onSubmit={handleCreateIncident} style={{ display: 'flex', flexDirection: 'column', gap: '1.25rem' }}>
              <p style={{ fontSize: '0.9rem', color: 'var(--color-text-muted)' }}>
                Manually report a new incident warning. This feeds the event loop and triggers the auto-remediation engine rules.
              </p>

              <div>
                <label style={{ fontSize: '0.85rem', fontWeight: 600, display: 'block', marginBottom: '0.4rem' }}>Target Service</label>
                <select 
                  className="input-field" 
                  value={selectedService}
                  onChange={e => setSelectedService(e.target.value)}
                  style={{ backgroundColor: 'var(--color-bg)' }}
                >
                  <option value="payment-service">payment-service (Node.js)</option>
                  <option value="auth-service">auth-service (Go)</option>
                  <option value="frontend">frontend (React)</option>
                  <option value="notification-service">notification-service (Python)</option>
                </select>
              </div>

              <div>
                <label style={{ fontSize: '0.85rem', fontWeight: 600, display: 'block', marginBottom: '0.4rem' }}>Failure / Incident Type</label>
                <select 
                  className="input-field" 
                  value={selectedIncidentType}
                  onChange={e => setSelectedIncidentType(e.target.value)}
                  style={{ backgroundColor: 'var(--color-bg)' }}
                >
                  <option value="crash_loop">CrashLoopBackOff (config panic/bug)</option>
                  <option value="oom_kill">OOMKill (memory threshold breach)</option>
                  <option value="security_event">Falco Runtime Threat Alert (unauthorized shell execution)</option>
                  <option value="resource_exhaustion">Traffic Overload (CPU spike)</option>
                </select>
              </div>

              <div>
                <label style={{ fontSize: '0.85rem', fontWeight: 600, display: 'block', marginBottom: '0.4rem' }}>Incident Symptom Description</label>
                <input 
                  type="text" 
                  className="input-field" 
                  placeholder="e.g., payment-service crashed due to memory leaks after processing webhook intents"
                  value={incidentTitle}
                  onChange={e => setIncidentTitle(e.target.value)}
                  required
                />
              </div>

              <button type="submit" className="btn btn-danger" style={{ alignSelf: 'flex-start', padding: '0.75rem 1.5rem' }} disabled={loading}>
                {loading ? 'Processing Remediation...' : 'Inject Outage Event'}
              </button>
            </form>
          </div>
        )}
      </main>

      {/* Footer */}
      <footer className="portal-footer">
        © 2026 AI GitOps Secure Self-Healing Kubernetes Platform. Systems Operational.
      </footer>
    </div>
  );
}

export default App;
