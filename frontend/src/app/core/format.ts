/** Date-only display in Canadian English, without shifting the day across time zones. */
export function formatDate(iso: string | null | undefined): string {
  if (!iso) return '';
  const [y, m, d] = iso.slice(0, 10).split('-').map(Number);
  return new Date(y, m - 1, d).toLocaleDateString('en-CA', { year: 'numeric', month: 'long', day: 'numeric' });
}

export function paragraphs(body: string): string[] {
  return body.split(/\n\s*\n/).map(p => p.trim()).filter(Boolean);
}

/** Map FastAPI 422 details ({loc: ['body', field], msg}) to field → message. */
export function fieldErrors(err: unknown): Record<string, string> {
  const out: Record<string, string> = {};
  const detail = (err as { error?: { detail?: unknown } })?.error?.detail;
  if (Array.isArray(detail)) {
    for (const d of detail as { loc?: unknown[]; msg?: string }[]) {
      const field = String(d.loc?.[d.loc.length - 1] ?? '');
      if (field && !out[field]) out[field] = (d.msg ?? 'Invalid value').replace(/^Value error, /, '');
    }
  }
  return out;
}

export function errorMessage(err: unknown, fallback = 'Something went wrong. Please try again.'): string {
  const detail = (err as { error?: { detail?: unknown } })?.error?.detail;
  return typeof detail === 'string' ? detail : fallback;
}
