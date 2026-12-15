import { Link } from 'react-router'
import { isInProgress, REVIEWABLE } from '../../api/jobs'
import type { Job, Role } from '../../api/types'
import { Button } from '../../components/Button'
import { ProgressBar } from '../../components/ProgressBar'
import { StatusBadge } from '../../components/StatusBadge'
import { formatDateTime, formatDuration, formatEta, formatRetention, formatSize } from '../../format'

export interface BatchPosition {
  index: number
  count: number
}

interface JobRowProps {
  job: Job
  role: Role
  batch: BatchPosition | null
  onDeleteResult: (job: Job) => void
}

function progressText(job: Job) {
  if (job.status === 'w_kolejce') return 'czeka w kolejce'
  const percent = `${Math.round(job.progress * 100)}%`
  return job.eta_s != null ? `${percent}, ${formatEta(job.eta_s)}` : percent
}

function expiry(job: Job) {
  if (job.status === 'wygasle') return <span className="muted">Dane usunięte</span>
  if (job.expires_at) return formatDateTime(job.expires_at)
  if (job.status === 'odrzucone' || job.status === 'blad') return <span className="muted">Nie dotyczy</span>
  return <span className="muted">{formatRetention(job.retention_s)} od zatwierdzenia</span>
}

export function JobRow({ job, role, batch, onDeleteResult }: JobRowProps) {
  const meta = [job.container?.toUpperCase(), job.duration_s != null ? formatDuration(job.duration_s) : null]
    .filter(Boolean)
    .join(', ')
  const review = job.status === 'do_przegladu' && role === 'redaktor'
  return (
    <tr>
      <th scope="row" className="job-file">
        <span className="job-name">{job.source}</span>
        <span className="job-meta">
          {meta}
          {batch && (
            <>
              {meta && ', '}
              <Link to={`/zadania?partia=${job.batch_id}`}>
                partia, plik {batch.index} z {batch.count}
              </Link>
            </>
          )}
        </span>
      </th>
      <td>
        <StatusBadge status={job.status} />
        {job.status === 'blad' && job.error && <p className="job-error">{job.error}</p>}
      </td>
      <td>
        {isInProgress(job.status) ? (
          <ProgressBar
            label={`Postęp ${job.source}`}
            value={job.status === 'w_kolejce' ? 0 : job.progress}
            valueText={progressText(job)}
          />
        ) : (
          <span className="muted">Nie dotyczy</span>
        )}
      </td>
      <td>{formatDateTime(job.created_at)}</td>
      <td>{expiry(job)}</td>
      <td>
        <div className="job-actions">
          {review && (
            <Link className="btn btn-primary" to={`/zadania/${job.id}/przeglad`} aria-label={`Przejrzyj ${job.source}`}>
              Przejrzyj
            </Link>
          )}
          {!review && REVIEWABLE.includes(job.status) && (
            <Link className="btn btn-secondary" to={`/zadania/${job.id}/przeglad`} aria-label={`Podgląd ${job.source}`}>
              Podgląd
            </Link>
          )}
          {job.result && (
            <>
              <a
                className="btn btn-secondary"
                href={`/api/jobs/${job.id}/result`}
                download={job.result.filename}
                aria-label={`Pobierz wynik ${job.source}`}
                title={`${job.result.filename}, ${formatSize(job.result.size_bytes)}`}
              >
                Pobierz wynik
              </a>
              {job.result.has_subtitles && (
                <>
                  <a
                    className="btn btn-secondary"
                    href={`/api/jobs/${job.id}/result/subtitles?format=srt`}
                    aria-label={`Pobierz napisy SRT ${job.source}`}
                  >
                    Napisy SRT
                  </a>
                  <a
                    className="btn btn-secondary"
                    href={`/api/jobs/${job.id}/result/subtitles?format=txt`}
                    aria-label={`Pobierz transkrypcję TXT ${job.source}`}
                  >
                    Transkrypcja TXT
                  </a>
                </>
              )}
              <Button variant="quiet" onClick={() => onDeleteResult(job)} aria-label={`Usuń wynik ${job.source}`}>
                Usuń wynik
              </Button>
            </>
          )}
        </div>
      </td>
    </tr>
  )
}
