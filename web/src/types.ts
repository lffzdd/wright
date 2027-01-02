import type { Quote } from "./components/quote/quotes";

export type ExecutionMode = "sandbox" | "host";

export type SessionLifecycle = "open" | "closing" | "closed";
export type SessionExecution = "idle" | "running" | "queued" | "waiting_for_input" | "cancelling";

export type FileReference = {
  kind: "file";
  path: string;
  name: string;
  project_id: string;
  external?: boolean;
};

/** An agent put together from blocks, with a name, to start conversations with. */
export type Work = {
  id: string;
  name: string;
  description: string;
  icon: string;
  color: string;
  instructions: string;
  instruction_tokens: number;
  /** The instructions it came with; missing for one that the person made. */
  ready_instructions?: string | null;
  /** Empty: the model new conversations use. */
  model: string;
  effort: string;
  /** null follows the settings. */
  blocks: string[] | null;
  /** Ids of the works fitted into it. */
  works: string[];
  /** What its knowledge block looks in, as `project:` or `everywhere:` and the id of a source. None is all. */
  knowledge: string[];
  /** The MCP servers and skills it has, by name and by id. None is all, also those added later. */
  servers: string[];
  skills: string[];
  /** What naming it costs the work it is fitted into. */
  mention_tokens: number;
  starters: Array<{ title: string; prompt: string }>;
  /** Comes with Wright; `changed` when the person has a version of their own. */
  builtin: boolean;
  changed: boolean;
  /** Where the workbench shows its blocks, column by column; null for how they come. */
  layout?: BlockPlace[][] | null;
  /** They were put in other places than those they come in. */
  own_layout?: boolean;
};
/** The works, and the default, of which only the instructions are kept with them. */
export type WorksView = { works: Work[]; default?: Work };
/** What a file with a work would bring: the work, those that come with it, and ids it names that are not there. */
/** One answer to a test question, with what the work was made of when it gave it. */
export type CheckAnswer = {
  text: string;
  made: Pick<Work, "instructions" | "works" | "knowledge" | "model" | "effort"> & Partial<Pick<Work, "servers" | "skills">> & { blocks: string[] };
  /** The model that answered. */
  model: string;
  tokens: number | null;
  seconds: number | null;
  /** What it did to the files, in a copy of the project that is gone; `patch` is empty for a long or binary one. */
  changes?: Array<{ path: string; additions: number; deletions: number; patch: string }>;
  /** Why a work that changes files could only read here. */
  read_only?: "" | "large" | "system" | "failed" | "hooks";
  /** What it wanted to do and could not. */
  refused: Array<{ tool: string; subject: string }>;
  project: string;
};

/** A question kept for a work: the answer that counts so far, and the newest one to compare with it. */
export type WorkCheck = {
  id: string; prompt: string; base: CheckAnswer | null; latest: CheckAnswer | null; error: string;
  state: "" | "waiting" | "running";
};

export type WorkChecks = { checks: WorkCheck[]; made: CheckAnswer["made"] | null; project: string };

export type SharedWork = { work: Work; includes: Work[]; missing: string[] };
export type WorkPatch = Partial<Omit<Work, "id" | "builtin" | "changed" | "instruction_tokens" | "mention_tokens" | "own_layout">>;
/** What a model puts together from one sentence. */
export type WorkDraft = {
  work: Pick<Work, "name" | "description" | "icon" | "color" | "instructions" | "starters"> & { blocks: string[] };
  /** Why each block; one that is not ready has to be set up first and is not on. */
  reasons: Array<{ id: string; why: string; ready: boolean }>;
  /** When it is to start by itself, in the user's words. */
  when: string;
  /** The same for a schedule; empty when it cannot be said like that. */
  cron: string;
  /** What only the user can say. */
  questions: string[];
};

export type SessionSummary = {
  /** The work it runs as; empty for Wright as the settings make it. */
  work?: string;
  /** Blocks of its own; null where it has those of the work. */
  blocks?: string[] | null;
  /** Presets it can call on that its own one does not bring. */
  works?: string[];
  session_id: string;
  project_id?: string;
  project_root?: string;
  status: string;
  lifecycle?: SessionLifecycle;
  execution?: SessionExecution;
  /** The process that runs this session, when it is not the console's own. */
  running_in?: { interface: string; pid: number };
  queue_reason?: string;
  /** Names the reason, for a translation with `queue_name` and `queue_pid`. */
  queue_code?: string;
  queue_name?: string;
  queue_pid?: string;
  agent_status?: string;
  user_goal?: string;
  /** What it keeps working toward over several turns. */
  goal?: SessionGoal | null;
  model?: string;
  reasoning_effort?: ReasoningEffort;
  /** Whether the current model has a reasoning effort to set. */
  takes_effort?: boolean;
  /** The levels the current model takes, from the least to the most. */
  effort_levels?: ReasoningEffort[];
  /** The level it uses when none is chosen; empty when its provider does not publish it. */
  default_effort?: ReasoningEffort | "";
  interaction_mode?: "agent" | "plan" | "ask";
  permission_mode?: string | null;
  environment?: "local" | "worktree";
  execution_mode?: ExecutionMode;
  execution_root?: string;
  branch_name?: string;
  /** The branch checked out when the session was last saved (live sessions: now); display only. */
  git_branch?: string | null;
  pending_interactions?: number;
  active: boolean;
  recoverable?: boolean;
  /** Hidden from the main list; listed under Archived until restored or deleted. */
  archived?: boolean;
  talked_at?: string;
};

export type GoalAction = "pause" | "resume" | "clear";
export type SessionGoal = {
  id: string; objective: string;
  status: "active" | "waiting" | "paused" | "blocked" | "done";
  /** Why it stands like that; `web.goal.state.*` says it. */
  code: string;
  /** Words of the last check, or of the provider after a failure. */
  reason: string;
  /** The check whether it is reached runs now. */
  judging: boolean;
  /** When it goes on by itself, in seconds. */
  resume_at: number | null;
  max_turns: number | null; max_tokens: number | null;
  turns: number; tokens: number; seconds: number;
};

export const REASONING_EFFORTS = ["default", "none", "minimal", "low", "medium", "high", "xhigh", "max"] as const;
export type ReasoningEffort = (typeof REASONING_EFFORTS)[number];

export type ApprovalDecision = "allow" | "session" | "always" | "deny" | "abort";

export type PermissionAudit = {
  reason_code?: string; source?: string; decision?: string; decided_at?: number; read_only?: boolean;
  /** The answer also saved a rule. */
  remembered?: boolean;
  /** That rule ends with the session. */
  session_only?: boolean;
  /** What the reviewer model of auto mode said, when it was asked. */
  review?: {
    decision: "allow" | "block" | "ask"; code: string; params?: Record<string, string>;
    category?: string; reason?: string; risk?: string; authorization?: string; model?: string; seconds?: number;
  };
};

export type ToolState = {
  call_id: string;
  name: string;
  arguments?: Record<string, unknown>;
  output?: string;
  ok?: boolean;
  err?: string;
  data?: unknown;
  // Interface-only payload from ToolResult.display (e.g. the plan checklist).
  display?: unknown;
  phase?: "planned" | "awaiting_approval" | "running" | "succeeded" | "failed";
  artifacts?: ArtifactRef[];
  /** How the permission check decided this call, from ToolResult.permission_audit. */
  permission_audit?: PermissionAudit;
  /** Client-only: how the person answered its approval, until the audit arrives with the result. */
  approval?: ApprovalDecision;
};

export type ArtifactRef = {
  id: string;
  media_type: string;
  name: string;
  size: number;
  run_id?: string;
  call_id?: string;
};

export type Attachment = {
  id: string;
  filename: string;
  media_type: string;
  size: number;
  width: number;
  height: number;
};

export type ActiveTurn = {
  turn_id?: string;
  run_id?: string;
  started_at?: string;
  prompt: string;
  attachments: Attachment[];
  quotes?: Quote[];
  reasoning: string;
  content: string;
  tools: ToolState[];
  /** Index of the model step whose text and reasoning are being streamed. */
  segment?: number;
};

export type HistoryTurn = {
  turn_id?: string;
  run_id?: string;
  status?: string;
  user: string;
  assistant: string;
  attachments?: Attachment[];
  tools?: ToolState[];
};

export type AgentView = {
  task_id: string;
  depth: number;
  content: string;
  tools: ToolState[];
  /** What it said before a call, in order; `content` holds only what it is writing now. */
  notes?: Array<{ before: string; text: string }>;
  status: string;
  /** From the parent's lifecycle updates (task.updated `agent_task`). */
  task?: string;
  /** The work or the definition it runs as. */
  agent?: string;
  /** A few words naming the job, when the model gave them. */
  title?: string;
  tool_call_id?: string;
  steps?: number | null;
  step_budget?: number | null;
  /** Unix seconds. */
  started_at?: number | null;
  ended_at?: number | null;
  total_tokens?: number | null;
  prompt_tokens?: number | null;
  cache_read_tokens?: number | null;
  error?: string;
  /** The stable code of a common failure, to explain it in the interface language. */
  error_code?: string;
  error_params?: Record<string, string>;
  /** The child's final answer, once it has one. */
  result?: string;
  parent_id?: string;
  cost_usd?: number | null;
  /** How often it was started: more than once when it was told to go on after it had ended. */
  rounds?: number;
  /** Its own directory while there are changes in it that nobody merged; "" when it has none. */
  worktree?: string;
  changed_files?: string[];
  request_usage?: {
    prompt_tokens: number | null;
    completion_tokens: number | null;
    total_tokens: number | null;
  };
};

/** What a push or pull request sends, resolved by the server before it asks. */
export type Publication = {
  kind: "push" | "pull_request";
  remote: string;
  url: string;
  configured_url?: string;
  branch: string;
  new_branch?: boolean;
  commit: string;
  commit_count: number;
  commits: Array<{ sha: string; subject: string }>;
  repository?: string;
  base?: string;
  head?: string;
  title?: string;
  body?: string;
  draft?: boolean;
};

export type Interaction = {
  request_id: string;
  /** The tool call it asks about. */
  call_id?: string;
  kind: "permission" | "ask_user";
  agent_task_id?: string;
  agent_depth?: number;
  question?: string;
  context?: string;
  options?: string[];
  /** It asks whether to put these blocks on. */
  blocks?: string[];
  tool_name?: string;
  subject?: string;
  reason?: string;
  reason_code?: string;
  reason_params?: Record<string, string>;
  summary_code?: string;
  summary_params?: Record<string, string>;
  risk_flags?: string[];
  targets?: string[];
  principal?: string;
  operation?: string;
  grant_summary?: string;
  preview?: string;
  preview_truncated?: boolean;
  /** What a file edit is going to change. */
  change?: { diff?: string; additions?: number; deletions?: number; diff_truncated?: boolean };
  risk_level?: "review" | "elevated";
  cwd?: string;
  command?: string;
  http_method?: string;
  http_target?: string;
  shell_note?: string;
  /** What the agent says the command does. */
  command_note?: string;
  execution_mode?: ExecutionMode;
  sandbox_readable?: string[];
  sandbox_writable?: string[];
  /** Everything but credentials can be read, not only `sandbox_readable`. */
  sandbox_reads_openly?: boolean;
  publication?: Publication;
  /** Private memory this call would send out. */
  private_memory?: { code: string; params?: Record<string, string> };
  choices?: Array<{
    id: string;
    label: string;
    scope: string;
    persistence: string;
    lifetime?: string; resource_kind?: string; operations?: string[]; resource?: PermissionResource;
    whole_project?: boolean;
  }>;
};

export type QueuedCommand = { command_id: string; prompt: string; attachments?: Attachment[]; quotes?: Quote[] };

export type Notice = {
  id: string;
  type: string;
  text: string;
  kind?: string;
  code?: string;
  params?: Record<string, string>;
};

/** Which blocks the conversation went on with, on a message from where they were others. */
export type BlockMark = {
  on: string[];
  work?: string;
  added?: string[];
  removed?: string[];
  /** Set when the preset is another one; empty for the default. */
  work_name?: string;
  /** Nobody typed the message: it only went on after a suggested block was put on. */
  said?: boolean;
};

export type TimelineItem = {
  id: string;
  blocks?: BlockMark;
  /** Client-only: when a streamed thought began, until its duration is known. */
  thinking_since?: string;
  /** When a tool started running in this browser; its duration is stamped from it on finish. */
  running_since?: string;
  turn_id?: string;
  /** A user message sent while its turn was already running. */
  interjection?: boolean;
  attachments?: Attachment[];
  /** What the person quoted with this message. */
  quotes?: Quote[];
  output?: string;
  kind: "text" | "reasoning" | "tool" | "shell" | "edit" | "approval" | "status" | "compaction" | "command" | "wake" | "moved" | "imported";
  status?: string;
  /** A shell command the person ran with `!`; `note` says what else there is to know about its end. */
  command?: string;
  exit_code?: number | null;
  /** The other coding agent that the conversation came from. */
  tool?: string;
  /** Where a session that moved went on, and with which branch. */
  environment?: "local" | "worktree";
  branch?: string;
  note?: string;
  /** Set on a resolved approval record in the transcript. */
  decision?: ApprovalDecision;
  /** Client-only, on a call: see ToolState.approval. */
  approval?: ApprovalDecision;
  run_id?: string;
  role?: string;
  text?: string;
  /** On a failed turn: which common failure `text` is, to explain it in the interface language. */
  code?: string;
  params?: Record<string, string>;
  /** The tool, or on a `wake` what made Wright go on by itself; `text` then says which one. */
  name?: string;
  phase?: string;
  call_id?: string;
  arguments?: Record<string, unknown>;
  result?: Record<string, unknown> | null;
  duration_ms?: number | null;
  order?: number;
  interaction?: Interaction;
  /**
   * Totals for the user run's result row, stamped on the last item of that turn.
   */
  turn_elapsed_ms?: number | null;
  turn_usage?: {
    input_tokens?: number | null; output_tokens?: number | null; cache_read_tokens?: number | null;
    cache_write_tokens?: number | null; reasoning_tokens?: number | null; cost_usd?: number | null;
  } | null;
  model_turns?: number | null;
  /** What the turn left changed in the project, its commands and subagents included; absent without a record. */
  turn_changes?: TurnChanges | null;
  /** Follow-up prompts the agent suggests after a turn; not sent by the server yet. */
  suggestions?: string[];
};

export type TurnChanges = {
  count: number;
  additions: number;
  deletions: number;
  /** The first hundred of `count`. */
  files: Array<{
    path: string; kind: string; additions: number; deletions: number; binary?: boolean; renamed_from?: string;
  }>;
};

/** One thing inside a context category, e.g. a single tool result or one MCP server's tools. */
export type ContextItem = {
  label: string;
  tokens: number;
  /** Fixed label to translate instead of `label`. */
  key?: string;
  detail?: string;
  count?: number;
  /** The memories in it, the first few. */
  names?: string[];
  folded?: boolean;
  loaded?: boolean;
  call_id?: string;
  mcp?: string;
  /** Natural-language text (a message or a paragraph), shown in the UI font. */
  prose?: boolean;
  /** Stable across the snapshot and the detail view. */
  id?: string;
  /** Turn the item belongs to; absent for what every request carries. */
  turn?: number;
  /** Detail view only: position in the request, the full content, its category. */
  seq?: number;
  content?: string;
  category?: string;
  /** Detail view only: the fields sent around the content, such as its role. */
  frame?: string;
  /** Kept by Wright, but not sent to the current provider. */
  unsent?: boolean;
  pictures?: Array<{ attachment?: string; artifact?: string; text?: string }>;
};

/** Tokens one turn adds, split by kind. */
export type ContextTurnParts = { text: number; reasoning: number; tool_calls: number; tool_results: number };

/** One user turn: everything from a person's message to the next one. */
export type ContextTurn = { index: number; label: string; record_id?: string; tokens: number; parts: ContextTurnParts };

export type ContextDetailQuery = { category: string } | { turn: number };

/** Every item of one category or turn, fetched on demand. */
export type ContextDetail = { items: ContextItem[]; tokens: number; category?: ContextCategory; turn?: ContextTurn };

/** The next request whole and in order, as it would be assembled now. */
export type ContextRequest = {
  items: ContextItem[];
  tokens: number;
  used?: number;
  /** The ring's total: the provider's last count plus estimates for what was added since. */
  calibrated_used?: number | null;
  limit?: number | null;
  turns?: ContextTurn[];
  /** Set for a session that does not run: put together from its last request, or from the conversation alone. */
  saved?: "request" | "conversation";
  /** Everything sent besides the messages and tools, such as the model and its effort. */
  params?: Record<string, unknown>;
  /** Only when asked for: the whole request as it goes out, with pictures named. */
  request?: Record<string, unknown>;
};

/** A model request kept in the session's request log, and what came back. */
export type RecordedRequest = ContextRequest & {
  meta?: { id?: string; at?: number; model?: string; transport?: string };
  response?: {
    content?: string; reasoning?: string; tool_calls?: unknown[]; finish_reason?: string | null;
    duration_ms?: number;
    usage?: {
      prompt_tokens?: number; completion_tokens?: number; cache_read_tokens?: number;
      cache_write_tokens?: number; reasoning_tokens?: number; cost_usd?: number; unpriced_requests?: number;
    } | null;
  };
};


/** One tool's share of a tool category: how many calls and their tokens. */
export type ContextToolSum = { label: string; count: number; tokens: number };

export type ContextGroup = "fixed" | "conversation" | "reserve";

export type ContextCategory = {
  id: string;
  tokens: number;
  share: number;
  /** Older snapshots have no group; the panel infers it from the id. */
  group?: ContextGroup;
  count?: number;
  /** The largest items, biggest first. */
  items?: ContextItem[];
  /** Tool categories only: items summed per tool, biggest first. */
  by_tool?: ContextToolSum[];
};

/** One request: the local estimate and, once it returned, the provider's prompt count. */
export type ContextPoint = { estimated: number; actual?: number };

export type ContextBreakdown = {
  kind?: string;
  exact?: boolean;
  total?: number;
  /** Tokens the request itself takes; `total` also counts the reply reserve. */
  used?: number;
  limit?: number | null;
  /** Older tool results folded for this request and the tokens that saved. */
  folded?: { count: number; tokens: number };
  system_prompt_contains_memory?: boolean;
  categories?: ContextCategory[];
  note?: string;
  /** While idle: what the last request remembered, which the estimate of the next one cannot know. */
  recalled?: ContextCategory | null;
  /** Estimated before any request was assembled. */
  preview?: boolean;
  /** Request size (same scale as `used`) past which older tool results fold. */
  fold_at?: number;
  /** Recent requests, oldest first. */
  history?: ContextPoint[];
  /** `used` anchored on the provider's count for the last request. */
  calibrated_used?: number;
  /** The request the total is anchored on. */
  anchor?: { actual: number; estimated: number };
  /** Conversation turns, oldest first; the oldest may be left out. */
  turns?: ContextTurn[];
  turns_omitted?: number;
};

export type ReviewChange = {
  path: string;
  /** Missing for the changes of one turn, which are for reading. */
  state?: string;
  origin?: string;
  kind?: string;
  display_kind?: string;
  rename_with?: string;
  review?: string;
  reversible?: boolean;
  current_sha256?: string | null;
  additions?: number;
  deletions?: number;
  binary?: boolean;
  truncated?: boolean;
  can_revert?: boolean;
  reason?: string;
  committed?: boolean;
  patch?: string;
  /** The tool calls that changed it, oldest first. */
  calls?: { tool_name?: string }[];
};

export type GitChangeScope = "working" | "unstaged" | "staged" | "branch";
export type ChangeScope = GitChangeScope | "session" | "turn";
export type GitChange = {
  path: string;
  old_path?: string;
  status: string;
  untracked?: boolean;
  staged?: boolean;
  unstaged?: boolean;
  additions?: number;
  deletions?: number;
  binary?: boolean;
  truncated?: boolean;
  size?: number;
  reason?: string;
  capabilities?: { stage?: boolean; unstage?: boolean; discard?: boolean; hunk?: boolean };
  /** The diff, when it is short enough to open with the list. */
  patch?: string;
};
export type ChangesSummary = {
  scope?: GitChangeScope;
  baseline: string;
  local_warning: boolean;
  git?: boolean;
  revision?: string;
  changes: GitChange[];
};
/** One directory's branch and how many of its files are not committed; null when Git did not answer. */
export type GitStatus = { git: boolean; branch: string | null; uncommitted_count: number | null };
export type ChangePatch = {
  path: string;
  patch: string;
  revision?: string;
  truncated: boolean;
  binary: boolean;
  reason?: string;
  unavailable?: boolean;
};
export type ChangeAction = "stage" | "unstage" | "discard" | "commit";
export type ChangeActionResult = { applied: boolean; results?: Array<Record<string, string>>; error?: string };
export type ReviewSummary = { changes: ReviewChange[]; revision?: string; semantics?: Record<string, string> };

export type WaitReason = {
  kind: "permission" | "ask_user" | "user_input" | "blocked"; request_ids: string[]; detail?: string;
};
export type PlanStep = {
  id: string; title: string; status: string; note?: string;
  started_at: number | null; ended_at: number | null; elapsed_ms?: number; wait_reason?: WaitReason;
};
export type PlanView = {
  objective?: string; status?: string; revision?: number; observed_at?: number; steps?: PlanStep[];
  wait_reason?: WaitReason;
};
export type PolicyDefault = {
  decision: "allow" | "ask" | "deny"; source: string; reason_code: string; reason_params: Record<string, string>;
};
export type EffectivePolicy = {
  operation: "file_read" | "file_write" | "shell";
  defaults: { in_scope: PolicyDefault; outside_scope: PolicyDefault };
  directories: string[];
  read_only: string[];
  rules: Array<{
    effect: "allow" | "ask" | "deny"; scope: "session" | "project" | "user"; rule: Record<string, unknown>;
    target: string; resource_kind: string; operations: string[]; tool: string; description: string;
    conditional: boolean; locked?: boolean;
  }>;
  constraints: string[]; precedence: string[];
};
export type SandboxStatus = {
  platform: string; provider: string; available: boolean; state: "ready" | "setup_required" | "initializing" | "failed";
  detail?: string;
};
/** Server-supplied rule facts, displayed without deriving new authority. */
export type PermissionResource = Record<string, unknown> & {
  kind?: string; command_match?: string; argv?: string[]; programs?: string[]; cwd?: string; sandbox_key?: string;
  execution_mode?: ExecutionMode;
  dialect?: string; path?: string; path_match?: string; scheme?: string; host?: string;
  port?: number; methods?: string[]; tool_name?: string; operations?: string[];
  host_match?: string; allow_private?: boolean;
  /** The tasks one answer covers, for a batch of subagents. */
  tasks?: string[];
};
export type Grants = {
  version: string;
  grants: Array<{
    id: string; source: string; lifetime: string; resource_kind: string; target: string; http_methods?: string[];
    operations: string[]; recursive: boolean; cwd?: string; tool?: string; version?: string; project_id?: string;
    resource?: PermissionResource; command_match?: string; argv?: string[]; sandbox_key?: string; dialect?: string;
    path?: string; path_match?: string;
  }>;
  sandbox?: SandboxStatus | null;
  sandbox_network_policy?: "deny" | "ask" | "allow";
  sandbox_egress_mode?: "proxy" | "legacy";
  permission_mode?: string; interaction_mode?: string; execution_mode?: ExecutionMode;
  boundary_codes?: string[];

  effective_policy: EffectivePolicy[];
};

/** A snapshot without the conversation, for a page that already follows the event stream. */
export type SessionPanels = Omit<Snapshot, "history" | "timeline" | "active_turn">;

/** A side conversation of a session, as the overview lists it. */
export type SideSummary = {
  session_id: string; title: string; talked_at: string; execution: string; pending_interactions: number;
};
export type BackgroundTask = {
  number: number; kind: "command" | "agent"; id: string; name: string; started_at: number | null; ports: number[];
  /** What a command runs; ``name`` may be the agent's own words for it. */
  command?: string;
};

export type Snapshot = {
  stream_id: string;
  last_seq: number;
  session: SessionSummary;
  history: HistoryTurn[];
  active_turn: ActiveTurn | null;
  agents?: AgentView[];
  plan: PlanView;
  pending_interactions: Interaction[];
  notices: Notice[];
  queued_commands: QueuedCommand[];
  queue_depth: number;
  timeline?: TimelineItem[];
  subagents?: Array<{
    task_id?: string; parent_id?: string | null; tool_call_id?: string; depth?: number; status?: string;
    task?: string; title?: string; agent?: string;
    started_at?: number | null; ended_at?: string | number | null;
    steps_used?: number; step_budget?: number; total_tokens?: number | null;
    prompt_tokens?: number | null; cache_read_tokens?: number | null;
    error?: string; error_code?: string; error_params?: Record<string, string>;
    result?: string; cost_usd?: number | null; rounds?: number; worktree?: string; changed_files?: string[];
  }>;
  /** What runs besides the conversation; subagents are listed here too. */
  background_tasks?: BackgroundTask[];
  accessed_files?: Array<{
    path: string; access?: string; tool?: string; call_id?: string; count?: number; tools?: Record<string, number>;
    last_calls?: Record<string, string>;
    /** Every call per tool, oldest first. */
    calls?: Record<string, string[]>;
  }>;
  context_breakdown?: ContextBreakdown;
  usage: {
    prompt_tokens: number | null;
    completion_tokens: number | null;
    total_tokens: number | null;
    request_prompt_tokens: number | null;
    request_completion_tokens: number | null;
    request_total_tokens: number | null;
    context_tokens: number | null;
    context_limit: number | null;
    /** Session totals not sent by the server yet; the context panel shows "—" until they arrive. */
    cache_read_tokens?: number | null;
    cost_usd?: number | null;
  };
  /** Configured MCP servers; not sent by the server yet. */
  mcp_servers?: McpServerView[];
  project_hooks?: ProjectHooksView;
};

/**
 * One configured MCP server. `tokens` is what its tool definitions take in the
 * context; `toggleable` is set only when the server accepts an on/off change.
 */
export type McpServerView = {
  name: string;
  status: "connected" | "connecting" | "disconnected" | "failed" | "auth_required" | "disabled" | "untrusted";
  tool_count: number;
  tokens?: number | null;
  error?: string | null;
  /** Why it is not usable, as a short code the console has advice for. */
  reason?: string;
  /** Tools of a connected server that were left out, and why. */
  notes?: string[];
  /** Commands a person can type. */
  prompts?: { command: string; description: string; arguments: { name: string; required: boolean }[] }[];
  toggleable?: boolean;
  /** What a server that waits for approval would run or contact. */
  summary?: string;
};

export type UiEvent = {
  version: number;
  stream_id: string;
  event_id: string;
  seq: number;
  emitted_at: string;
  project_id: string;
  session_id: string;
  turn_id?: string;
  type: string;
  payload: Record<string, unknown>;
};

export type ViewState = Snapshot & {
  permissions_revision?: number;
  /** The last event after which files in the session's directory may differ. */
  files_revision?: number;
  seen: string[];
  connection: "connecting" | "connected" | "reconnecting" | "disconnected" | "closed";
  resync?: boolean;
};

export type FolderListing = {
  path: string;
  parent: string | null;
  home: string;
  git: boolean;
  entries: Array<{ name: string; path: string; git: boolean }>;
  truncated: boolean;
};

export type SettingScope = "user" | "project";

export type BlockTool = {
  name: string; tokens: number;
  /** Switched off: the switch that does it, its own or that of the tool it cannot do without. */
  off?: string;
  /** Left out while commands are on, which do the same. */
  covered?: boolean;
};
/** What the model is told about a tool, word for word. */
export type ToolText = { name: string; description: string; parameters: Record<string, unknown>; on_demand: boolean };
/** A file with standing instructions, such as AGENTS.md. */
export type InstructionFile = {
  path: string; tokens: number;
  /** The user's own, which applies in every project. */
  personal: boolean;
};
/** One block of an agent, and what it adds to every request. */
export type BlockView = {
  id: string; group: string; tokens: number; prompt_tokens: number; tools: BlockTool[];
  /** The setting that also has to be on. */
  switch: string;
  /** What has to be set up first; empty when nothing. */
  needs: "" | "model" | "server" | "setup" | "system" | "tools";
  /** The environment variable that decides that setting. */
  locked?: string;
  /** The files that the project's instructions come from. */
  files?: InstructionFile[];
  /** Its cost shows only once a session has used it. */
  unmeasured?: boolean;
  /** What each MCP server or skill in it costs, as far as that is known. */
  parts?: Record<string, number>;
};
/** What stands in one place of the page, in every preset: a block, or a group. Which are on does not depend on it. */
export type BlockPlace = {
  /** Of a group, as the user calls it; one that starts with "@" is ours, and an empty one goes by its blocks. */
  name: string;
  blocks: string[];
};
export type BlocksView = {
  blocks: BlockView[];
  /** The tools that come with reading while commands, which search as well, are off. */
  search?: BlockTool[];
  /** The ones that are on, in the order of the board. */
  on: string[];
  preset: string;
  presets: Record<string, string[]>;
  basic: { tokens: number; prompt_tokens: number; tools: BlockTool[] };
  /** Comes along with the first of these blocks. */
  lookup: {
    tokens: number; blocks: string[];
    /** Without any of those, the short tools of these blocks are sent as they are, which adds this much. */
    in_full?: Record<string, number>;
  };
  /** The tool that says which block is missing. It is there while one of these is. */
  offer?: { tokens: number; blocks: string[] };
  /** Whose costs they are. Empty when it is not known, and they are as high as they can be. */
  model?: string;
  /** Column by column, from top to bottom. */
  layout?: BlockPlace[][];
  /** The user has put them in other places than those they come in. */
  own_layout?: boolean;
  /** In the settings: which file decides, and the variable that does so before any file. */
  source?: string;
  locked?: string;
  /** The variable that decides which tools are off. */
  tools_locked?: string;
  /** In a session: it has a set of its own, all of that set, and what it would have without one. */
  own?: boolean;
  chosen?: string[];
  usual?: string[];
  /** The presets it can call on: those of its own one, and others that were named in it. */
  works?: string[];
};

/** One typed runtime setting, as GET /settings describes it. */
export type RuntimeSetting = {
  key: string;
  kind: "str" | "int" | "bool" | "choice" | "path" | "list";
  choices: string[];
  minimum: number | null;
  description: string;
  default: unknown;
  value: unknown;
  source: "default" | SettingScope | "env";
  user_value: unknown;
  project_value: unknown;
  env: string[];
  env_override: boolean;
  /** The variable that decides the value, when one does. */
  env_set?: string | null;
  scopes: SettingScope[];
};

export type ProviderProtocol = "auto" | "chat" | "responses" | "messages";
export type ProviderState = "ready" | "key_refused" | "needs_key" | "needs_base_url" | "disabled";

/** One provider as ~/.wright/providers.json and the environment leave it; never a key. */
export type ProviderStatus = {
  id: string;
  name: string;
  base_url: string | null;
  /** Variable holding the key; empty when the endpoint takes none. */
  key_env: string;
  protocol: ProviderProtocol;
  builtin: boolean;
  enabled: boolean;
  /** "chatgpt" when the provider also takes a ChatGPT sign-in. */
  sign_in: string;
  needs_base_url: boolean;
  status: ProviderState;
  credential: "api_key" | "chatgpt" | "none" | null;
  key_set: boolean;
  protocol_in_use: string;
  manual_models?: string[];
  /** The model list last fetched from the provider, if ever. */
  listed: { count: number; fetched_at: number; error: string | null } | null;
};

export type ProviderTemplate = Pick<ProviderStatus, "id" | "name" | "base_url" | "key_env" | "protocol">;

export type ProviderForm = {
  template?: string;
  id?: string;
  name?: string;
  base_url?: string;
  protocol?: ProviderProtocol;
  needs_key?: boolean;
};

export type ModelPriceInfo = { input: number; output: number; cache_read: number | null };
export type ModelCapability = "vision" | "tools" | "reasoning";

export type CatalogModelInfo = {
  /** What to store in llm.model: the bare name, or provider/model. */
  ref: string;
  name: string;
  provider: string;
  context_window: number | null;
  preset: boolean;
  price: ModelPriceInfo | null;
  capabilities?: ModelCapability[];
  source: "catalog" | "listed" | "manual";
  enabled?: boolean;
  /** Its reasoning effort levels; empty when it has none. */
  efforts?: ReasoningEffort[];
  default_effort?: ReasoningEffort | "";
};

export type ModelOverview = {
  config: { path: string; error: string | null };
  /** Why a new session would not start with the effective llm.model or llm.memory_model. */
  problems?: Record<string, string>;
  providers: ProviderStatus[];
  models: CatalogModelInfo[];
  automatic_choices?: string[];
  role_choices?: string[];
  /** Providers the add form can prefill. */
  templates: ProviderTemplate[];
  /** Knowledge-base models of ready providers, as provider/model. */
  embedding_models?: string[];
  image_models?: string[];
  transcription_models?: string[];
  /** The image models that offer a choice of quality. */
  image_qualities?: Record<string, string[]>;
  rerank_models?: string[];
};

export type ChatGPTView = {
  connected: boolean;
  sharing: boolean;
  email: string;
  usage_url: string;
  /** Why the last browser sign-in failed, until the next one starts. */
  login_error?: string;
};

export type EditorId = "vscode" | "cursor" | "windsurf" | "zed" | "sublime";

export type EditorDetectionView = {
  /** Which code editor opens on a plain click, or null for the OS default / uninstalled explicit choice. */
  resolved: EditorId | null;
  /** Which code editor `auto` resolves to on this machine. */
  auto: EditorId | null;
  /** Supported code editors detected on this machine. */
  installed: EditorId[];
};

export type RuntimeSettingsView = {
  /** Installed version and host platform metadata. */
  app?: { version: string; platform: string };
  paths: { user: string; project: string | null; instructions?: string; home?: string; project_root?: string | null };
  settings: RuntimeSetting[];
  warnings: string[];
  /** Absent from servers older than the provider overview. */
  models?: ModelOverview;
  /** Local ChatGPT plan connection; never includes tokens. */
  chatgpt?: ChatGPTView;
  /** Detected desktop code editors for `ui.file_editor` and Open-in-Editor buttons. */
  editors?: EditorDetectionView;
  /** Process switches that stay environment-only, shown read-only. */
  environment?: Array<{ name: string; value: string | null; description: string }>;
};

/** The source and optional masked preview of a locally saved provider key. */
export type SecretPlace = "keychain" | "file";
export type SecretSource = SecretPlace | "env" | "missing";
export type SecretsView = {
  path: string;
  secrets: Array<{ name: string; group: "models" | "search" | "knowledge"; source: SecretSource; preview?: string; unreadable?: boolean }>;
  /** Which keychain this system has; empty when it has none. */
  keychain?: "macos" | "windows" | "linux" | "";
  /** Where a key saved now goes. */
  storage?: SecretPlace;
  /** After a move: why keys stayed where they were. */
  failed?: Record<string, string>;
};

export type PermissionRuleRow = {
  id: string;
  effect: "allow" | "ask" | "deny";
  scope: "session" | SettingScope;
  text: string;
  description: string;
  locked: boolean;
  /** No tool has the name the rule gives, so it never applies. */
  no_effect?: boolean;
  /** What such a rule probably meant; empty when that is not clear. */
  suggestion?: string;
  /** A built-in sandbox read-only allow; listed only while the switch is on. */
  read_only_command?: boolean;
};
export type PermissionDefaultsView = {
  mode: string;
  modes: string[];
  path: string;
  project_path?: string | null;
  project: boolean;
  rules: PermissionRuleRow[];
  read_only_commands?: boolean;
};

/** A branch of the project, as its checkout can switch to it. */
export type BranchView = {
  name: string; remote: boolean; current: boolean;
  /** Seconds since 1970 of its last commit. */
  used_at: number | null;
  /** Another directory that has it checked out, so that this one cannot; empty without one. */
  elsewhere: string;
};

/** Documents of the open project, or of all of them. */
export type KnowledgeWhere = "project" | "everywhere";
export type KnowledgeSourceView = {
  id: string;
  /** `path` is read where it is; `file` and `page` are Wright's copies. */
  kind: "path" | "file" | "page";
  name: string; path: string; folder: boolean; url?: string;
  /** Seconds since 1970. */
  fetched: number | null;
  size: number | null;
  state: "ready" | "working" | "waiting" | "problem"; reason: string;
  documents: number; passages: number;
  /** How many files of a folder cannot be searched. */
  skipped_count: number;
};
/** The files of one source, with paths below it. */
export type KnowledgeFilesView = {
  documents: Array<{ path: string; size: number }>;
  skipped: Array<{ path: string; reason: string }>;
};
export type KnowledgeScopeView = {
  sources: KnowledgeSourceView[]; truncated: boolean;
  job: { running: boolean; done: number; total: number; error: string };
};
export type KnowledgeStatusView = {
  enabled: boolean; search: "keyword" | "hybrid";
  embedding: { model: string; problem: string };
  rerank: { model: string; problem: string; active: boolean };
  /** Null without an open project. */
  project: KnowledgeScopeView | null;
  everywhere: KnowledgeScopeView;
};
export type KnowledgeHitView = {
  content: string; score: number; source: string; line: number | null; page?: number;
  chunk_index: number | null; chunk_total: number | null; methods: Array<"keyword" | "vector">;
};
export type KnowledgeSearchView = { mode: "keyword" | "hybrid"; reranked: boolean; note: string; hits: KnowledgeHitView[] };


export type SkillScope = "project" | "shared" | "user" | "plugin" | "builtin";
export type SkillFileRow = {
  id: string; scope: SkillScope; description: string; enabled: boolean;
  /** Off in this project only. */
  off_here: boolean;
  /** Another skill of the same name is used in its place. */
  shadowed: boolean;
  /** Why it does not load, or "". */
  error: string;
};
export type SkillFileView = {
  id: string; scope: SkillScope; text: string; revision: string; path: string;
  /** The other files it brings along; `file_count` counts them all. */
  files: string[]; file_count: number;
};
export type SkillSwitchesView = {
  skills: Array<{ id: string; name: string; description: string; enabled: boolean; off_here: boolean }>;
  errors: string[];
  /** WRIGHT_DISABLED_SKILLS decides; the switches cannot change it. */
  locked: boolean;
};

export type McpTransport = "stdio" | "http" | "sse";
export type McpServerRow = {
  name: string;
  scope: SettingScope;
  transport: McpTransport | "unknown";
  command: string;
  args: string[];
  url: string;
  /** Names only; values stay on disk. */
  env: string[];
  headers: string[];
  enabled?: boolean;
  problem: string | null;
  shadowed: boolean;
  active: boolean;
  /** The file the entry is in. */
  file?: string;
  /** What it runs or contacts, without credentials. */
  summary?: string;
  /** The user's answer to a server the repository brings along. */
  approval?: "approved" | "rejected" | "unasked";
};
/** The console that runs without a terminal. */
export type BackgroundView = { available: boolean; running: boolean; serves_this_page: boolean; at_login: boolean };
/** Reaching this console from a phone, through a relay. */
export type RemoteView = {
  enabled: boolean;
  relay: string;
  has_password: boolean;
  state: "off" | "connecting" | "connected" | "failed";
  problem: string;
  devices: { id: string; name: string; paired_at: number; seen_at: number; notifications: boolean }[];
};
/** `code` is the QR code of `url`, a row per entry with "1" for the dark squares. */
export type PhoneInvitation = { url: string; expires_at: number; code: string[] };
/** Wright's extension in the browsers the user works in. */
export type UserBrowserView = {
  available: boolean;
  /** What has to be installed first; empty when nothing. */
  support: string;
  folder: string;
  /** Browsers that are prepared for the extension. */
  browsers: string[];
  /** Browsers in which it runs now. */
  connected: string[];
};
export type PluginRow = {
  name: string; version: string; description: string; enabled: boolean;
  source: string; commit: string; ref: string;
  skills: string[]; agents: string[]; mcp_servers: string[]; language_servers: string[];
  /** Those of the skills that are commands. */
  commands: string[];
  /** What each skill, command and subagent is for, by its name. */
  about: Record<string, string>;
  programs: string[]; unsupported_hooks: string[]; problems: string[];
};
/** How many of each kind a plugin has; kinds it has none of are left out. */
export type PluginParts = Partial<Record<"skills" | "commands" | "agents" | "mcp_servers" | "language_servers" | "hooks", number>>;
/** A plugin as a marketplace describes it. */
export type MarketPlugin = {
  name: string; title: string; description: string; category: string; author: string; homepage: string;
  installs: number; installed: boolean;
  /** The kind of place it is in, when Wright cannot get it from there. */
  unavailable: string;
  /** Null while it is not known. */
  parts: PluginParts | null;
  /** Where its code can be read; empty when that is not on GitHub. */
  code: string;
};
export type Marketplace = {
  name: string; source: string; official: boolean;
  /** Read where it is, so it is always current. */
  folder: boolean;
  /** Seconds since 1970; null before the first download. */
  updated: number | null;
  stale: boolean; problem: string; plugins: MarketPlugin[];
};
/** What came of installing or updating: done, or a question to answer first. */
export type PluginOutcome =
  | { status: "installed" | "updated"; plugin: PluginRow; plugins: PluginRow[] }
  | { status: "confirm"; plugin: PluginRow; programs: string[] }
  | { status: "choose"; names: string[] }
  | { status: "current" };
export type McpConfigView = {
  project_trusted: boolean;
  files: Partial<Record<SettingScope, { path: string; error: string | null }>>;
  servers: McpServerRow[];
};
/** A null value keeps the stored one. */
export type McpServerForm = {
  scope: SettingScope;
  transport: McpTransport;
  command?: string;
  args?: string[];
  url?: string;
  env?: Record<string, string | null>;
  headers?: Record<string, string | null>;
  previous?: string;
  /** Names among env and headers whose values go to where API keys are kept. */
  secret?: string[];
};
/** Something a person fills in before a server can be used. */
export type McpInput = {
  name: string; description: string; required: boolean; secret: boolean; default: string; choices: string[];
};
/** A server that can be added. "{{0}}" in a value stands for the first input. */
export type McpListing = {
  id: string; title: string; publisher: string; description: string; website: string;
  transport: McpTransport; url: string; command: string;
  /** In groups that are used together or not at all, such as an option and its value. */
  args: string[][];
  env: Record<string, string>; headers: Record<string, string>; inputs: McpInput[];
};

export type HookRun = {
  id: string; time: number; event: string; hook: string;
  result: "allowed" | "denied" | "changed" | "failed" | "failed_blocked";
  /** Null for runs recorded before durations were. */
  duration_ms: number | null;
  /** Why it was denied, or the error; empty otherwise. */
  detail: string;
};
/** The hooks a repository brings along. They run once the person approved them. */
export type ProjectHooksView = {
  status: "none" | "unasked" | "approved" | "rejected";
  files: string[];
  hooks: { event: string; matcher: string; command: string }[];
  /** Files and hooks that Wright cannot use. */
  problems: { file: string; text: string; code?: string; params?: Record<string, string> }[];
};

/** What new worktrees of a project start from and get. */
export type WorktreeSetupView = {
  status: "none" | "unasked" | "approved" | "rejected";
  /** Where the commands are written down; empty without any. */
  file: string;
  commands: string[];
  problem: string;
  patterns: string[];
  /** The first of the files that would be copied now. */
  files: string[];
  files_total: number;
  branches: BranchView[];
};

export type HooksView = {
  /** The file sessions opened from now on will read; empty for none. */
  path: string;
  /** Named by --hooks-config rather than by the setting. */
  from_option?: boolean;
  error: string | null;
  code?: string;
  params?: Record<string, string>;
  /** Sessions open in this console, and those whose loaded hooks differ from the file. */
  open_sessions?: number;
  outdated_sessions?: number;
  hooks: Array<{ event: string; name: string; matcher: string; command: string[]; timeout: number }>;
};

export type ModelUsageDay = {
  day: string;
  cost_usd: number;
  tokens: number;
  input_tokens?: number;
  output_tokens?: number;
  requests: number;
  unknown?: number;
  reserved_usd?: number;
  pending?: number;
};

/** One model's usage this month, for one way of paying for it. */
export type ModelUsageRow = {
  /** "" for requests recorded before models were. */
  model: string;
  provider: string;
  /** "plan" (a sign-in such as ChatGPT), "key" (an API key), "free" (no credential) or "". */
  billing: string;
  requests: number;
  input_tokens: number;
  output_tokens: number;
  cache_read_tokens: number;
  cache_write_tokens: number;
  reasoning_tokens: number;
  cost_usd: number;
  /** Requests with no known price. */
  unknown: number;
};

/** Without a work: requests of older versions, and those that no conversation made. */
export type WorkUsageRow = {
  work: string;
  requests: number;
  tokens: number;
  input_tokens: number;
  cache_read_tokens: number;
  output_tokens: number;
};

/** One that is due and not answered yet, of any project. Times are epoch seconds. */
export type Reminder = {
  run_id: string;
  schedule_id: string;
  project_id: string;
  project: string;
  session_id: string;
  text: string;
  /** When it was meant for; `told_at` moves when the person wants to hear of it again. */
  due_at: number;
  told_at: number;
};

/** How a schedule went last, while nobody has looked at it. `count`: so many times it went wrong in a row. */
export type RunNews = {
  kind: "failed" | "refused" | "asks" | "done";
  run_id: string;
  openable: boolean;
  error: string;
  refused: number;
  count: number;
  /** What it could not go on without. */
  question: string;
};

/** What a scheduled run was not allowed to do.
 * `why` says what keeps it from being allowed here; empty when it can be. */
/** The schedule of a run and how its runs went, the newest first. */
export type RunsBeside = {
  schedule: string; name: string; work: string;
  runs: { id: string; status: string; at: number; openable: boolean; refused: number; question: string }[];
};

export type RunRefusal = {
  id: string;
  kind: "site" | "read" | "write" | "path" | "program" | "commands" | "command" | "publish" | "tool" | "call";
  target: string;
  why: "" | "rule" | "each_time" | "credential" | "unsafe";
  allowed: boolean;
};
/** `schedule`: null once it is deleted. */
export type RunRefusals = { schedule: string | null; items: RunRefusal[] };

export type WorksRecent = {
  /** This month's tokens by work, over all projects as on the usage page. */
  tokens: Record<string, number>;
  /** Every schedule that has run, with its last run. `at` is in seconds. */
  schedules: Array<{
    id: string; name: string; work: string;
    run: {
      id: string; status: string; error: string; at: number; openable: boolean; refused: number; question: string;
    };
    news: RunNews | null;
  }>;
};

export type ModelUsageView = {
  month: string;
  days: ModelUsageDay[];
  models?: ModelUsageRow[];
  works?: WorkUsageRow[];
  recent_days?: Array<{ day: string; cost_usd: number; tokens: number; requests: number }>;
  totals?: {
    cost_usd: number;
    tokens: number;
    input_tokens: number;
    output_tokens: number;
    cache_read_tokens?: number;
    cache_write_tokens?: number;
    reasoning_tokens?: number;
    requests: number;
    sessions: number;
    avg_session_minutes: number | null;
    unknown: number;
    reserved_usd: number;
    pending: number;
  };
  comparison?: {
    previous_month: string;
    previous_cost_usd: number;
    has_previous_data: boolean;
    delta_pct: number | null;
  };
  forecast?: {
    elapsed_days: number;
    total_days: number;
    projected_cost_usd: number;
  };
};

/** Where the conversation should scroll: an exact row, else the turn's prompt. */
/** What one subagent did, laid out like the session's timeline, and the ids of its model requests. */
/** What a merge of a subagent's directory did. With conflicts nothing was changed. */
export type SubagentMerge = {
  task_id: string; applied: boolean; merged_files: string[];
  conflicts: { file: string; kind: "both_changed" | "deleted_here" | "deleted_there"; marked: boolean }[];
};

export type SubagentTimeline = { task_id: string; items: TimelineItem[]; requests: string[] };

/** Something to show in the conversation; `agentTaskId` opens that subagent's card under its spawn call. */
export type MessageTarget = { contextId?: string; tocId?: string; callId?: string; agentTaskId?: string };

/** An interactive shell the person opened; it belongs to the project, not to a session. */
export type UserTerminal = {
  terminal_id: string;
  title: string;
  shell: string;
  cwd: string;
  created_at: number;
  running: boolean;
  /** A command is running; only shells with integration (zsh, bash) report it. */
  busy: boolean;
  exit_code: number | null;
};

export type UserTerminalsView = { available: boolean; reason: string | null; terminals: UserTerminal[] };

/** A configuration file as GET /settings/files/{key} shows it: read-only, API key values masked. */
export type ConfigFileView = {
  key: string; path: string; exists: boolean; masked: boolean; text: string; truncated: boolean;
};

/** Files changed since a message, and what a rewind to it can do with each. */
export type RewindFiles = {
  /** `during` names the command a file changed under, when it was not an edit of the agent. */
  files: { path: string; action: "restore" | "delete" | "unchanged" | "blocked"; reason: string; during?: string }[];
  revision: string;
};

export type ChatGPTLogin = {
  ok: boolean; connected: boolean; sharing: boolean; email: string; usage_url: string;
  /** Where to sign in. */
  url: string;
};
