export interface JobStepRecord {
  name: string;
  status: 'pending' | 'running' | 'done' | 'failed';
  startedAt?: string;
  finishedAt?: string;
  elapsedMs?: number;
  detail?: string;
}

export interface JobPartRecord {
  status: 'pending' | 'running' | 'done' | 'failed';
  error?: string | null;
  elapsedMs?: number;
  opaquePixels?: number;
  thumbnailUrl?: string | null;
}

export interface DuplicateWarning {
  part: string;
  duplicatedPart: string;
  share: number;
  afterShare?: number;
  fixed: boolean;
}

export interface JobRecord {
  id: string;
  status: 'queued' | 'running' | 'done' | 'failed';
  filename: string;
  createdAt: string;
  updatedAt: string;
  baseUrl: string;
  imageModel: string;
  llmModel: string;
  error: string | null;
  nonRiggableReason: string | null;
  steps: JobStepRecord[];
  parts: Record<string, JobPartRecord>;
  warnings?: DuplicateWarning[];
  score: {
    mad_in_character: number;
    pct_pixels_off_gt40: number;
    character_coverage: number;
  } | null;
  analysisSummary: {
    riggable: boolean;
    reason: string;
    view?: string;
    framing?: string;
    parts?: string[];
  } | null;
  hasModel: boolean;
}

export interface ConnectionCheckResponse {
  ok: boolean;
  models: string[];
  imageModel: string | null;
  llmModel: string | null;
  imageModelExists: boolean | null;
  llmModelExists: boolean | null;
}

async function parseErrorDetail(resp: Response): Promise<string> {
  try {
    const data = (await resp.json()) as { detail?: string };
    if (typeof data.detail === 'string' && data.detail.trim()) {
      return data.detail;
    }
  } catch {
    // fallback below
  }
  return `HTTP ${resp.status} ${resp.statusText}`.trim();
}

export async function checkConnection(params: {
  baseUrl: string;
  apiKey: string;
  imageModel: string;
  llmModel: string;
}): Promise<ConnectionCheckResponse> {
  const resp = await fetch('/api/connection/check', {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      'X-Api-Key': params.apiKey,
    },
    body: JSON.stringify({
      baseUrl: params.baseUrl,
      imageModel: params.imageModel,
      llmModel: params.llmModel,
    }),
  });
  if (!resp.ok) {
    throw new Error(await parseErrorDetail(resp));
  }
  return (await resp.json()) as ConnectionCheckResponse;
}

export async function createJob(params: {
  file: File;
  baseUrl: string;
  apiKey: string;
  imageModel: string;
  llmModel: string;
}): Promise<{ id: string }> {
  const form = new FormData();
  form.append('image', params.file);
  form.append('baseUrl', params.baseUrl);
  form.append('imageModel', params.imageModel);
  form.append('llmModel', params.llmModel);

  const resp = await fetch('/api/jobs', {
    method: 'POST',
    headers: {
      'X-Api-Key': params.apiKey,
    },
    body: form,
  });
  if (!resp.ok) {
    throw new Error(await parseErrorDetail(resp));
  }
  return (await resp.json()) as { id: string };
}

export async function listJobs(): Promise<JobRecord[]> {
  const resp = await fetch('/api/jobs');
  if (!resp.ok) {
    throw new Error(await parseErrorDetail(resp));
  }
  return (await resp.json()) as JobRecord[];
}

export async function getJob(jobId: string): Promise<JobRecord> {
  const resp = await fetch(`/api/jobs/${encodeURIComponent(jobId)}`);
  if (!resp.ok) {
    throw new Error(await parseErrorDetail(resp));
  }
  return (await resp.json()) as JobRecord;
}

export async function deleteJob(jobId: string): Promise<void> {
  const resp = await fetch(`/api/jobs/${encodeURIComponent(jobId)}`, {
    method: 'DELETE',
  });
  if (!resp.ok) {
    throw new Error(await parseErrorDetail(resp));
  }
}

export async function regeneratePart(params: {
  jobId: string;
  partId: string;
  baseUrl: string;
  apiKey: string;
  imageModel: string;
}): Promise<{ job: JobRecord; regeneratedPart: string }> {
  const resp = await fetch(
    `/api/jobs/${encodeURIComponent(params.jobId)}/parts/${encodeURIComponent(params.partId)}/regenerate`,
    {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'X-Api-Key': params.apiKey,
      },
      body: JSON.stringify({
        baseUrl: params.baseUrl,
        imageModel: params.imageModel,
      }),
    },
  );
  if (!resp.ok) {
    throw new Error(await parseErrorDetail(resp));
  }
  return (await resp.json()) as { job: JobRecord; regeneratedPart: string };
}

export function jobModelUrl(jobId: string): string {
  return `/api/jobs/${encodeURIComponent(jobId)}/model/model.json`;
}

export function jobExportZipUrl(jobId: string): string {
  return `/api/jobs/${encodeURIComponent(jobId)}/export.zip`;
}
