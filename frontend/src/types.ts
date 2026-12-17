export interface AuthUser {
  id: string;
  username: string;
  role: string;
}

export interface ProjectRecord {
  id: string;
  name: string;
  path: string;
  framework: string;
  version: string;
  package_manager: string | null;
  install_status: string;
  running_status: string;
  assigned_port: number | null;
  frontend_entry: string | null;
  backend_entry: string | null;
  build_command: string | null;
  dev_command: string | null;
  prod_command: string | null;
  install_command: string | null;
  env_file: string | null;
  database_id: string | null;
  storage_path: string | null;
  storage_bytes: number;
  last_backup_at: string | null;
  last_deployment_at: string | null;
  restart_policy: string;
  metadata_json: string;
  created_at: string;
  updated_at: string;
}

export interface InstallationStep {
  title: string;
  command: string | null;
  cwd: string;
  description: string;
  requires_approval: boolean;
}

export interface InstallationPlan {
  project_id: string | null;
  project_name: string;
  project_path: string;
  framework: string;
  package_manager: string | null;
  steps: InstallationStep[];
  warnings: string[];
  detected: Record<string, unknown>;
}

export interface ManagedDatabaseRecord {
  id: string;
  name: string;
  engine: 'sqlite' | 'mysql' | 'postgresql';
  file_path: string | null;
  connection_uri: string | null;
  project_id: string | null;
  size_bytes: number;
  table_count: number;
  status: string;
  last_checked_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface ProcessState {
  project_id: string;
  project_name: string;
  pid: number | null;
  port: number | null;
  command?: string;
  status: string;
  restart_policy?: string;
  restart_count?: number;
  uptime_seconds: number;
  url: string | null;
  started_at?: string | null;
}

export interface BackupRecord {
  id: string;
  project_id: string | null;
  database_id: string | null;
  backup_type: 'full' | 'database' | 'storage';
  archive_path: string;
  manifest_sha256: string;
  size_bytes: number;
  file_count: number;
  verified: number;
  notes: string | null;
  created_at: string;
}

export interface DeploymentRecord {
  id: string;
  project_id: string;
  adapter: string;
  environment: string;
  status: string;
  build_output_path: string | null;
  target_url: string | null;
  artifact_path: string | null;
  log_path: string | null;
  error_message: string | null;
  created_at: string;
  completed_at: string | null;
}

export interface SystemMetrics {
  timestamp: string;
  platform: { os: string; release: string; hostname: string; cpu_count: number };
  cpu_percent: number;
  memory: { total_bytes: number; used_bytes: number; available_bytes: number; percent: number };
  disk: { total_bytes: number; used_bytes: number; free_bytes: number; percent: number };
  overview: {
    total_projects: number;
    running_projects: number;
    stopped_projects: number;
    installing_projects: number;
    database_count: number;
    database_total_bytes: number;
    storage_total_bytes: number;
  };
  processes: ProcessState[];
  recent_errors: Array<Record<string, any>>;
  recent_activities: Array<Record<string, any>>;
}

export interface DiagnosticIssue {
  severity: 'critical' | 'warning' | 'info';
  category: string;
  title: string;
  description: string;
  cause: string | null;
  recommended_fix: string;
  retry_command: string | null;
  project_id: string | null;
}

export interface DoctorReport {
  status: 'healthy' | 'degraded' | 'critical';
  checks_passed: number;
  issue_count: number;
  issues: DiagnosticIssue[];
}

export type PageKey =
  | 'overview'
  | 'projects'
  | 'install'
  | 'databases'
  | 'storage'
  | 'drive'
  | 'processes'
  | 'backups'
  | 'deployments'
  | 'monitor'
  | 'logs'
  | 'settings'
  | 'security';
