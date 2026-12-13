import React, { useState, useEffect, useMemo } from 'react';
import { marked } from 'marked';
import DOMPurify from 'dompurify';
import {
  Trash2,
  Play,
  RotateCcw,
  XCircle,
  Copy,
  Check,
  ChevronDown,
  ChevronUp,
  Clock,
  CalendarDays,
  BookOpen,
  Plus,
  X,
  Edit3,
  BellOff,
  History
} from 'lucide-react';
import { Task, Context, TaskFrequency } from '../store';
import { ContextSelectModal } from './ContextSelectModal';
import { EditScheduleModal } from './EditScheduleModal';
import { WsdotMap, WsdotMapAlertItem } from './WsdotMap';
import { apiUrl } from '../api';

const escapeHtmlAttr = (str: string): string =>
  str
    .replace(/&/g, '&amp;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;');

const sanitizeHref = (rawHref: string): string | null => {
  const trimmed = rawHref.trim();
  if (!trimmed) return null;
  if (trimmed.startsWith('#') || trimmed.startsWith('/')) {
    return trimmed;
  }
  try {
    const parsed = new URL(trimmed);
    if (parsed.protocol === 'http:' || parsed.protocol === 'https:' || parsed.protocol === 'mailto:') {
      return trimmed;
    }
    return null;
  } catch {
    return null;
  }
};

// Configure marked to open all output markdown links in a new tab
marked.use({
  renderer: {
    link(this: any, arg: any, title?: string, text?: string) {
      let href = '';
      let titleStr = '';
      let linkText = '';

      if (typeof arg === 'object' && arg !== null) {
        href = arg.href || '';
        titleStr = arg.title || '';
        linkText = arg.tokens && this?.parser?.parseInline ? this.parser.parseInline(arg.tokens) : (arg.text || href);
      } else {
        href = arg || '';
        titleStr = title || '';
        linkText = text || href;
      }

      const safeHref = sanitizeHref(href);
      if (!safeHref) {
        return linkText;
      }

      const escapedHref = escapeHtmlAttr(safeHref);
      const titleAttr = titleStr ? ` title="${escapeHtmlAttr(titleStr)}"` : '';
      return `<a href="${escapedHref}" target="_blank" rel="noopener noreferrer"${titleAttr}>${linkText}</a>`;
    }
  }
});

/** Maps a task to its `status-badge--*` color modifier (recurring frequency takes precedence over status). */
const getBadgeVariant = (task: Task): string | null => {
  switch (task.frequency) {
    case 'DAILY':
      return 'daily';
    case 'WEEKLY':
      return 'weekly';
    case 'MONTHLY':
      return 'monthly';
  }
  switch (task.status) {
    case 'SUCCESS':
    case 'COMPLETED':
      return 'success';
    case 'PARTIAL_SUCCESS':
      return 'partial';
    case 'NO_RESULT':
      return 'no-result';
    case 'RUNNING':
      return 'running';
    case 'PENDING':
      return 'pending';
    case 'FAILED':
      return 'failed';
    default:
      return null; // base .status-badge neutral colors
  }
};

const getBadgeLabel = (task: Task, isStarting: boolean): string => {
  if (task.frequency !== 'ONCE') {
    return task.frequency === 'DAILY' && task.weekday_only ? 'WEEKDAYS' : task.frequency;
  }
  switch (task.status) {
    case 'PARTIAL_SUCCESS':
      return 'PARTIAL SUCCESS';
    case 'NO_RESULT':
      return 'NO RESULT';
    case 'PENDING':
      return isStarting ? 'STARTING' : 'QUEUED';
    default:
      return task.status;
  }
};

interface TaskItemProps {
  task: Task;
  onDelete: (id: number, needCancel: boolean) => void;
  onRetry: (id: number) => void;
  onRunNow: (id: number) => void;
  onCancel: (id: number) => void;
  onTaskUpdated?: (updatedTask: Task) => void;
  isRecurringRunning?: boolean;
  runStage?: 'IDLE' | 'STARTING' | 'QUEUED' | 'RUNNING';
}

export const TaskItem: React.FC<TaskItemProps> = ({
  task,
  onDelete,
  onRetry,
  onRunNow,
  onCancel,
  onTaskUpdated,
  isRecurringRunning = false,
  runStage
}) => {
  const [isExpanded, setIsExpanded] = useState(false);
  const [copied, setCopied] = useState(false);
  const [tzAbbreviation, setTzAbbreviation] = useState('');
  const [showContextModal, setShowContextModal] = useState(false);
  const [showScheduleModal, setShowScheduleModal] = useState(false);
  const [isLocalStarting, setIsLocalStarting] = useState(false);
  const [isLocalRetrying, setIsLocalRetrying] = useState(false);

  useEffect(() => {
    if (runStage === 'RUNNING' || runStage === 'QUEUED' || runStage === 'IDLE') {
      setIsLocalStarting(false);
    }
  }, [runStage]);

  useEffect(() => {
    if (!isLocalStarting) return;
    const timer = setTimeout(() => setIsLocalStarting(false), 8000);
    return () => clearTimeout(timer);
  }, [isLocalStarting]);

  useEffect(() => {
    if (
      task.status === 'RUNNING' ||
      task.status === 'SUCCESS' ||
      task.status === 'COMPLETED' ||
      task.status === 'PARTIAL_SUCCESS' ||
      task.status === 'NO_RESULT' ||
      task.status === 'FAILED' ||
      task.status === 'CANCELLED'
    ) {
      setIsLocalRetrying(false);
    }
  }, [task.status]);

  useEffect(() => {
    if (!isLocalRetrying) return;
    const timer = setTimeout(() => setIsLocalRetrying(false), 8000);
    return () => clearTimeout(timer);
  }, [isLocalRetrying]);

  useEffect(() => {
    const tz =
      new Intl.DateTimeFormat('en-US', { timeZoneName: 'short' })
        .formatToParts(new Date())
        .find((p) => p.type === 'timeZoneName')?.value || '';
    setTzAbbreviation(tz);
  }, []);

  const toLocalDate = (dateStr: string | null) => {
    if (!dateStr) return new Date();
    if (!dateStr.endsWith('Z') && !/[+-]\d{2}(?::?\d{2})?$/.test(dateStr)) {
      return new Date(dateStr + 'Z');
    }
    return new Date(dateStr);
  };

  const handleCopy = async (e: React.MouseEvent) => {
    e.stopPropagation();
    try {
      await navigator.clipboard.writeText(task.prompt);
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    } catch {
      const ta = document.createElement('textarea');
      ta.value = task.prompt;
      document.body.appendChild(ta);
      ta.select();
      document.execCommand('copy');
      document.body.removeChild(ta);
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    }
  };

  const handleRemoveContext = async (contextId: number) => {
    try {
      const res = await fetch(apiUrl(`/tasks/${task.id}/contexts/${contextId}`), {
        method: 'DELETE'
      });
      if (res.ok) {
        const updated = await res.json();
        if (onTaskUpdated) onTaskUpdated(updated);
      }
    } catch (err) {
      console.error('Failed to remove context:', err);
    }
  };

  const handleAddContexts = async (newContexts: Context[]) => {
    try {
      const currentIds = (task.contexts || []).map((c) => c.id);
      const combinedIds = Array.from(new Set([...currentIds, ...newContexts.map((c) => c.id)]));
      const res = await fetch(apiUrl(`/tasks/${task.id}/contexts`), {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ context_ids: combinedIds })
      });
      if (res.ok) {
        const updated = await res.json();
        if (onTaskUpdated) onTaskUpdated(updated);
      }
    } catch (err) {
      console.error('Failed to add contexts to task:', err);
    }
  };

  const handleUpdateSchedule = async (updatedData: {
    prompt?: string;
    frequency: TaskFrequency;
    hour_of_day: number;
    weekday_only?: boolean;
    day_of_week?: number;
    day_of_month?: number;
    silent_if_no_result?: boolean;
    max_history_runs?: number | null;
  }) => {
    const res = await fetch(apiUrl(`/tasks/${task.id}`), {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(updatedData)
    });
    if (res.ok) {
      const updated = await res.json();
      if (onTaskUpdated) onTaskUpdated(updated);
      setShowScheduleModal(false);
    } else {
      const err = await res.json().catch(() => ({}));
      throw new Error(err.detail || 'Failed to update schedule');
    }
  };

  const formatSchedule = (t: Task) => {
    const hh = String(t.hour_of_day ?? 0).padStart(2, '0') + ':00';
    if (t.frequency === 'DAILY') {
      return t.weekday_only ? `Every weekday (Mon-Fri) at ${hh}` : `Every day at ${hh}`;
    }
    if (t.frequency === 'WEEKLY') {
      const days = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'];
      const dayName = days[t.day_of_week ?? 0] || 'Monday';
      return `Every week on ${dayName} at ${hh}`;
    }
    if (t.frequency === 'MONTHLY') {
      const d = t.day_of_month ?? 1;
      const suffix =
        d % 10 === 1 && d !== 11 ? 'st' : d % 10 === 2 && d !== 12 ? 'nd' : d % 10 === 3 && d !== 13 ? 'rd' : 'th';
      return `Day ${d}${suffix} of every month at ${hh}`;
    }
    return '';
  };

  const hasOutput = task.outputs && task.outputs.length > 0 && task.status !== 'RUNNING';
  const latestOutput = hasOutput ? task.outputs[task.outputs.length - 1].content : '';

  const { cleanMarkdown, mapAlerts } = useMemo(() => {
    if (!latestOutput) return { cleanMarkdown: '', mapAlerts: [] as WsdotMapAlertItem[] };
    const match = latestOutput.match(/```wsdot-map-data\s*([\s\S]*?)\s*```/);
    if (match) {
      try {
        const parsed = JSON.parse(match[1]);
        const cleaned = latestOutput.replace(/```wsdot-map-data\s*[\s\S]*?\s*```/, '').trim();
        return {
          cleanMarkdown: cleaned,
          mapAlerts: Array.isArray(parsed) ? (parsed as WsdotMapAlertItem[]) : []
        };
      } catch (e) {
        console.error('Failed to parse wsdot-map-data:', e);
      }
    }
    return { cleanMarkdown: latestOutput, mapAlerts: [] as WsdotMapAlertItem[] };
  }, [latestOutput]);

  const parsedHtml = useMemo(() => {
    if (!hasOutput || !cleanMarkdown) return '';
    const rawHtml = marked.parse(cleanMarkdown, { async: false, gfm: true, breaks: true }) as string;
    return DOMPurify.sanitize(rawHtml, { ADD_ATTR: ['target', 'rel'] });
  }, [hasOutput, cleanMarkdown]);

  const canEditContext = task.frequency !== 'ONCE' || task.status === 'PENDING' || task.status === 'FAILED';
  const isStartingNow = runStage === 'STARTING' || isLocalStarting;
  const badgeVariant = getBadgeVariant(task);
  const badgeClassName = badgeVariant ? `status-badge status-badge--${badgeVariant}` : 'status-badge';
  const badgeLabel = getBadgeLabel(task, isStartingNow);

  return (
    <div className={`glass-card task-card animate-fade-in ${task.status}`}>
      <div className="task-header">
        <div className="task-badges">
          <span className={badgeClassName}>{badgeLabel}</span>
          {task.silent_if_no_result && (
            <span
              className="meta-pill"
              title="Silent on NO_RESULT: Telegram notification is skipped if 0 matching results are found"
            >
              <BellOff size={11} /> Silent on No Result
            </span>
          )}
          {Boolean(task.max_history_runs) && (
            <span
              className="meta-pill"
              title={`Keep latest ${task.max_history_runs} runs: older runs and log files are purged automatically`}
            >
              <History size={11} /> Keep {task.max_history_runs} runs
            </span>
          )}
        </div>

        <span className="task-title">
          {task.prompt}
        </span>

        {/* Task Actions */}
        <div className="task-actions">
          {task.frequency !== 'ONCE' && (
            <>
              <button
                className="secondary btn-sm"
                onClick={(e) => {
                  e.stopPropagation();
                  setShowScheduleModal(true);
                }}
                title="Edit task prompt and schedule"
              >
                <Edit3 size={12} /> Edit Task
              </button>
              {(() => {
                const isStarting = runStage === 'STARTING' || isLocalStarting;
                const isQueued = !isStarting && runStage === 'QUEUED';
                const isRunning = !isStarting && !isQueued && (runStage === 'RUNNING' || isRecurringRunning);
                const isBusy = isStarting || isQueued || isRunning;

                return (
                  <button
                    className="secondary btn-sm"
                    disabled={isBusy}
                    onClick={(e) => {
                      e.stopPropagation();
                      if (!isBusy) {
                        setIsLocalStarting(true);
                        onRunNow(task.id);
                      }
                    }}
                    title={
                      isStarting
                        ? 'Starting task...'
                        : isQueued
                          ? 'Task is queued in database'
                          : isRunning
                            ? 'Task is currently running'
                            : 'Run task immediately'
                    }
                  >
                    {isStarting ? (
                      <>
                        <span className="spinner spinner--sm"></span>
                        <span>Starting task...</span>
                      </>
                    ) : isQueued ? (
                      <>
                        <Clock size={12} color="var(--color-primary-active)" />
                        <span>Queued...</span>
                      </>
                    ) : isRunning ? (
                      <>
                        <span className="spinner spinner--sm"></span>
                        <span>Task running...</span>
                      </>
                    ) : (
                      <>
                        <Play size={12} />
                        <span>Run Now</span>
                      </>
                    )}
                  </button>
                );
              })()}
            </>
          )}
          {(task.status === 'FAILED' || task.status === 'CANCELLED' || task.status === 'NO_RESULT') &&
            task.frequency === 'ONCE' && (
              <button
                className="primary btn-sm"
                disabled={isLocalRetrying}
                onClick={(e) => {
                  e.stopPropagation();
                  if (!isLocalRetrying) {
                    setIsLocalRetrying(true);
                    onRetry(task.id);
                  }
                }}
                title={isLocalRetrying ? 'Starting task...' : 'Retry this task'}
              >
                {isLocalRetrying ? (
                  <>
                    <span className="spinner spinner--sm"></span>
                    <span>Starting task...</span>
                  </>
                ) : (
                  <>
                    <RotateCcw size={12} />
                    <span>Retry</span>
                  </>
                )}
              </button>
            )}
          {(task.status === 'COMPLETED' ||
            task.status === 'SUCCESS' ||
            task.status === 'PARTIAL_SUCCESS' ||
            task.status === 'NO_RESULT') && (
            <button
              className={`secondary btn-sm${copied ? ' is-copied' : ''}`}
              onClick={handleCopy}
            >
              {copied ? <Check size={12} /> : <Copy size={12} />}
              {copied ? 'Copied!' : 'Copy'}
            </button>
          )}
          {task.status === 'RUNNING' && (
            <button
              className="danger btn-sm"
              onClick={(e) => {
                e.stopPropagation();
                onCancel(task.id);
              }}
            >
              <XCircle size={12} /> Cancel
            </button>
          )}
          <button
            className="secondary btn-sm btn-sm--icon hover-danger"
            onClick={(e) => {
              e.stopPropagation();
              onDelete(task.id, task.status === 'RUNNING' || isRecurringRunning || runStage === 'RUNNING');
            }}
            title="Delete Task"
          >
            <Trash2 size={12} />
          </button>
        </div>
      </div>

      {/* Context Badges & Add Context Button */}
      <div className="chip-row">
        <span className="chip-row-label">
          <BookOpen size={12} color="var(--color-primary)" /> Context:
        </span>
        {task.contexts && task.contexts.length > 0 ? (
          task.contexts.map((ctx) => (
            <span key={ctx.id} className="chip">
              {ctx.name}
              {canEditContext && (
                <button
                  className="chip-remove"
                  onClick={(e) => {
                    e.stopPropagation();
                    handleRemoveContext(ctx.id);
                  }}
                  title="Remove context from task"
                >
                  <X size={11} />
                </button>
              )}
            </span>
          ))
        ) : (
          <span className="chip-empty">None</span>
        )}

        {canEditContext && (
          <button
            className="secondary chip-add"
            onClick={(e) => {
              e.stopPropagation();
              setShowContextModal(true);
            }}
            title="Add context to this task"
          >
            <Plus size={11} /> Add Context
          </button>
        )}

        {canEditContext && (
          <ContextSelectModal
            isOpen={showContextModal}
            onClose={() => setShowContextModal(false)}
            alreadySelectedIds={(task.contexts || []).map((c) => c.id)}
            onAdd={handleAddContexts}
            title={`Add Context to Task #${task.id}`}
          />
        )}
      </div>

      {/* Time Stamp and Expandable Toggle */}
      <div className="task-footer">
        <span className="task-timestamp">
          {task.frequency !== 'ONCE' ? <Clock size={12} /> : <CalendarDays size={12} />}
          {task.frequency !== 'ONCE'
            ? `${formatSchedule(task)} ${tzAbbreviation}`
            : task.status === 'RUNNING'
              ? `Started: ${toLocalDate(task.started_at).toLocaleTimeString()} ${tzAbbreviation}`
              : task.status === 'PENDING'
                ? `${isStartingNow ? 'Starting' : 'Queued at'}: ${toLocalDate(task.created_at).toLocaleTimeString()} ${tzAbbreviation}`
                : task.status === 'CANCELLED'
                  ? `Cancelled at: ${toLocalDate(task.updated_at).toLocaleTimeString()} ${tzAbbreviation}`
                  : `Last Run: ${toLocalDate(task.updated_at).toLocaleString()} ${tzAbbreviation}`}
        </span>

        {hasOutput && (
          <button className="link-button" onClick={() => setIsExpanded(!isExpanded)}>
            {isExpanded ? (
              <>
                Hide Result <ChevronUp size={12} />
              </>
            ) : (
              <>
                View Result <ChevronDown size={12} />
              </>
            )}
          </button>
        )}
      </div>

      {/* Collapsible output display with custom markdown renderer */}
      {isExpanded && hasOutput && (
        <div className="output-container" onClick={(e) => e.stopPropagation()}>
          {mapAlerts && mapAlerts.length > 0 && (
            <WsdotMap alerts={mapAlerts} />
          )}

          <div
            className="markdown-body"
            onClick={(e) => {
              const target = (e.target as HTMLElement).closest('a');
              if (target && target.getAttribute('href')) {
                target.setAttribute('target', '_blank');
                target.setAttribute('rel', 'noopener noreferrer');
              }
            }}
            dangerouslySetInnerHTML={{ __html: parsedHtml }}
          />
        </div>
      )}

      {task.frequency !== 'ONCE' && (
        <EditScheduleModal
          isOpen={showScheduleModal}
          onClose={() => setShowScheduleModal(false)}
          task={task}
          onSave={handleUpdateSchedule}
        />
      )}
    </div>
  );
};
