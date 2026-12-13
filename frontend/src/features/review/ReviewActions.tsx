import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { useNavigate } from 'react-router'
import { ApiError } from '../../api/client'
import { jobs } from '../../api/endpoints'
import type { Job } from '../../api/types'
import { Button } from '../../ui/Button'
import { ConfirmDialog } from '../../ui/Dialog'
import { useToast } from '../../ui/Toast'
import { analysisKey } from './analysisModel'
import styles from './ReviewPanels.module.css'

type Decision = 'approve' | 'reject'

/** Zatwierdzenie (render wyniku) albo odrzucenie zadania; oba z potwierdzeniem. */
export function ReviewActions({ job, summary }: { job: Job; summary: string }) {
  const client = useQueryClient()
  const navigate = useNavigate()
  const notify = useToast()
  const [asking, setAsking] = useState<Decision | null>(null)

  const decide = useMutation({
    mutationFn: (decision: Decision) => (decision === 'approve' ? jobs.approve(job.id) : jobs.reject(job.id)),
    onSuccess: (updated, decision) => {
      client.removeQueries({ queryKey: analysisKey(job.id) })
      client.setQueryData(['job', job.id], updated)
      void client.invalidateQueries({ queryKey: ['jobs'] })
      notify(
        decision === 'approve'
          ? `Zatwierdzono: ${job.source}. Trwa przygotowanie wyniku.`
          : `Odrzucono: ${job.source}. Wynik nie powstanie.`,
        'success',
      )
      navigate('/zadania')
    },
    onError: (error) => {
      setAsking(null)
      notify(error.message, 'error')
      if (error instanceof ApiError && error.status === 409) {
        void client.invalidateQueries({ queryKey: ['job', job.id] })
      }
    },
  })

  return (
    <div className={styles.decision}>
      <p className={styles.meta}>{summary}</p>
      <div className={styles.formActions}>
        <Button variant="secondary" onClick={() => setAsking('reject')}>
          Odrzuć
        </Button>
        <Button variant="primary" onClick={() => setAsking('approve')}>
          Zatwierdź i renderuj
        </Button>
      </div>
      <ConfirmDialog
        open={asking === 'approve'}
        onOpenChange={(open) => !open && setAsking(null)}
        title="Zatwierdzić i wyrenderować wynik?"
        description={`${summary} Po zatwierdzeniu korekty nie będą już możliwe.`}
        confirmLabel="Zatwierdź"
        pending={decide.isPending}
        onConfirm={() => decide.mutate('approve')}
      />
      <ConfirmDialog
        open={asking === 'reject'}
        onOpenChange={(open) => !open && setAsking(null)}
        title="Odrzucić zadanie?"
        description="Wynik nie powstanie, a materiał źródłowy zostanie usunięty po upływie okresu retencji. Tej decyzji nie można cofnąć."
        confirmLabel="Odrzuć zadanie"
        danger
        pending={decide.isPending}
        onConfirm={() => decide.mutate('reject')}
      />
    </div>
  )
}
