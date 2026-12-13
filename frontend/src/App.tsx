import React, { useEffect, useState } from 'react';
import { useAtom } from 'jotai';
import { tasksAtom, isLoadingTasksAtom, isInitialLoadedAtom, currentPageAtom } from './store';
import { TaskForm } from './components/TaskForm';
import { TaskList } from './components/TaskList';
import { ContextManager } from './components/ContextManager';
import { Cpu, LayoutDashboard, Settings, RefreshCw, AlertCircle } from 'lucide-react';
import { apiUrl } from './api';

export const App: React.FC = () => {
  const [tasks, setTasks] = useAtom(tasksAtom);
  const [isLoading, setIsLoading] = useAtom(isLoadingTasksAtom);
  const [isInitialLoaded, setIsInitialLoaded] = useAtom(isInitialLoadedAtom);
  const [currentPage, setCurrentPage] = useAtom(currentPageAtom);
  const [sseError, setSseError] = useState<string | null>(null);
  const [sseReconnectKey, setSseReconnectKey] = useState(0);

  // Setup SSE Task Stream
  useEffect(() => {
    setIsLoading(true);
    const eventSource = new EventSource(apiUrl('/tasks/stream'));

    eventSource.onmessage = (event) => {
      try {
        const data = JSON.parse(event.data);
        setTasks(data);
        setIsLoading(false);
        setIsInitialLoaded(true);
        setSseError(null);
      } catch (err) {
        console.error('Failed to parse SSE task data:', err);
        setIsLoading(false);
        setIsInitialLoaded(true);
      }
    };

    eventSource.onerror = (err) => {
      console.error('Task stream SSE connection error:', err);
      setIsLoading(false);
      setIsInitialLoaded(true);
      setSseError('Unable to connect to the backend task stream. Make sure the backend server is running.');
    };

    return () => {
      eventSource.close();
    };
  }, [setTasks, setIsLoading, setIsInitialLoaded, sseReconnectKey]);

  const fetchTasks = async () => {
    setIsLoading(true);
    try {
      const res = await fetch(apiUrl('/tasks'));
      if (res.ok) {
        const data = await res.json();
        setTasks(data);
        setSseError(null);
      } else {
        setSseError(`Backend returned HTTP ${res.status} while loading tasks.`);
      }
    } catch (err) {
      console.error('Failed to manually fetch tasks:', err);
      setSseError('Unable to reach the backend server. Please check that it is running and retry.');
    } finally {
      setIsLoading(false);
      setIsInitialLoaded(true);
    }
  };

  const handleRetryConnection = () => {
    setSseError(null);
    setSseReconnectKey((prev) => prev + 1);
    fetchTasks();
  };

  return (
    <div className="container animate-fade-in">
      {/* Navigation and Title Header */}
      <header
        style={{
          display: 'flex',
          justifyContent: 'space-between',
          alignItems: 'center',
          marginBottom: '3rem',
          paddingBottom: '1.5rem',
          borderBottom: '1.5px solid var(--color-border)',
          flexWrap: 'wrap',
          gap: '1.5rem'
        }}
      >
        <div style={{ display: 'flex', alignItems: 'center', gap: '0.8rem' }}>
          <div
            style={{
              background: 'var(--color-primary)',
              padding: '0.6rem',
              borderRadius: '12px',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
              boxShadow: '0 4px 14px rgba(251, 146, 60, 0.35)'
            }}
          >
            <Cpu size={24} color="#ffffff" />
          </div>
          <h1 style={{ fontSize: '1.75rem', fontWeight: 800 }}>
            LocalLLM <span style={{ color: 'var(--color-primary)' }}>Agent</span>
          </h1>
        </div>

        <nav style={{ display: 'flex', gap: '1rem', alignItems: 'center', flexWrap: 'wrap' }}>
          <span
            onClick={() => setCurrentPage('dashboard')}
            style={{
              display: 'flex',
              alignItems: 'center',
              gap: '0.4rem',
              cursor: 'pointer',
              padding: '0.6rem 1rem',
              borderRadius: '8px',
              fontSize: '0.9rem',
              fontWeight: 600,
              transition: 'all 0.2s',
              backgroundColor: currentPage === 'dashboard' ? 'var(--color-primary-soft)' : 'transparent',
              color: currentPage === 'dashboard' ? 'var(--color-primary-active)' : 'var(--color-text-muted)',
              border: currentPage === 'dashboard' ? '1px solid var(--color-primary-border)' : '1px solid transparent'
            }}
            onMouseEnter={(e) => {
              if (currentPage !== 'dashboard') {
                e.currentTarget.style.color = 'var(--color-text-main)';
                e.currentTarget.style.backgroundColor = 'var(--color-bg-alt)';
              }
            }}
            onMouseLeave={(e) => {
              if (currentPage !== 'dashboard') {
                e.currentTarget.style.color = 'var(--color-text-muted)';
                e.currentTarget.style.backgroundColor = 'transparent';
              }
            }}
          >
            <LayoutDashboard size={16} /> Dashboard
          </span>
          <span
            onClick={() => setCurrentPage('contexts')}
            style={{
              display: 'flex',
              alignItems: 'center',
              gap: '0.4rem',
              cursor: 'pointer',
              padding: '0.6rem 1rem',
              borderRadius: '8px',
              fontSize: '0.9rem',
              fontWeight: 600,
              transition: 'all 0.2s',
              backgroundColor: currentPage === 'contexts' ? 'var(--color-primary-soft)' : 'transparent',
              color: currentPage === 'contexts' ? 'var(--color-primary-active)' : 'var(--color-text-muted)',
              border: currentPage === 'contexts' ? '1px solid var(--color-primary-border)' : '1px solid transparent'
            }}
            onMouseEnter={(e) => {
              if (currentPage !== 'contexts') {
                e.currentTarget.style.color = 'var(--color-text-main)';
                e.currentTarget.style.backgroundColor = 'var(--color-bg-alt)';
              }
            }}
            onMouseLeave={(e) => {
              if (currentPage !== 'contexts') {
                e.currentTarget.style.color = 'var(--color-text-muted)';
                e.currentTarget.style.backgroundColor = 'transparent';
              }
            }}
          >
            <Settings size={16} /> Context Manager
          </span>

          <button
            className="secondary"
            onClick={fetchTasks}
            disabled={isLoading}
            style={{ padding: '0.6rem 1rem', borderRadius: '8px' }}
          >
            <RefreshCw
              size={14}
              style={{
                animation: isLoading ? 'spin 1.2s linear infinite' : undefined
              }}
            />
            {isLoading ? 'Refreshing...' : 'Refresh Status'}
          </button>
        </nav>
      </header>

      {/* Main dashboard body */}
      <main>
        {currentPage === 'dashboard' && (
          <div>
            <TaskForm onTaskCreated={fetchTasks} />

            <div
              style={{
                display: 'flex',
                justifyContent: 'space-between',
                alignItems: 'center',
                margin: '2rem 0 1rem 0'
              }}
            >
              <h2 style={{ fontSize: '1.35rem', fontWeight: 700 }}>Task Dashboard Queue</h2>
            </div>

            {sseError && (
              <div
                role="alert"
                style={{
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'space-between',
                  gap: '1rem',
                  flexWrap: 'wrap',
                  padding: '0.85rem 1.1rem',
                  marginBottom: '1.25rem',
                  borderRadius: '10px',
                  background: 'var(--color-error-bg)',
                  color: 'var(--color-error)',
                  border: '1px solid var(--color-error)',
                  fontSize: '0.9rem'
                }}
              >
                <div style={{ display: 'flex', alignItems: 'center', gap: '0.55rem' }}>
                  <AlertCircle size={18} style={{ flexShrink: 0 }} />
                  <span>{sseError}</span>
                </div>
                <button
                  type="button"
                  className="secondary btn-sm"
                  onClick={handleRetryConnection}
                  disabled={isLoading}
                >
                  <RefreshCw size={13} /> Retry Connection
                </button>
              </div>
            )}

            {!isInitialLoaded ? (
              <div
                className="glass-card"
                style={{
                  display: 'flex',
                  flexDirection: 'column',
                  justifyContent: 'center',
                  alignItems: 'center',
                  padding: '5rem 2rem',
                  color: 'var(--color-text-muted)',
                  fontSize: '1rem',
                  gap: '1rem',
                  border: '1.5px dashed var(--color-border)',
                  borderRadius: '16px'
                }}
              >
                <span className="spinner spinner--lg"></span>
                <span>Loading tasks history...</span>
              </div>
            ) : (
              <TaskList tasks={tasks} onTasksUpdated={setTasks} />
            )}
          </div>
        )}
        {currentPage === 'contexts' && <ContextManager />}
      </main>
    </div>
  );
};
export default App;
