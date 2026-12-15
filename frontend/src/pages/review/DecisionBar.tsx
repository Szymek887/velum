import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { useNavigate } from 'react-router'
import { apiFetch } from '../../api/client'
import { JOBS_KEY } from '../../api/jobs'
import type { Job, Review } from '../../api/types'
import { Button } from '../../components/Button'
import { Dialog, DialogClose } from '../../components/Dialog'
import { useToast } from '../../components/toast-context'
import { formatRetention } from '../../format'
import { messageOf } from '../auth/errors'

interface DecisionBarProps {
  jobId: string
  review: Review
  /** Trwa zapis korekty: decyzja czeka, aż serwer ją przyjmie. */
  saving: boolean
}

const TRACKING_NOTE = 'Poczekaj na zakończenie śledzenia ręcznych masek.'

/** Decyzja redaktora (WF-27, szkic B): odrzucenie albo zatwierdzenie z eksportem. */
export function DecisionBar({ jobId, review, saving }: DecisionBarProps) {
  const [open, setOpen] = useState<'approve' | 'reject' | null>(null)
  const client = useQueryClient()
  const toast = useToast()
  const navigate = useNavigate()
  const tracking = review.tracks.some((t) => t.tracking === 'w_toku')
  const retention = formatRetention(review.job.retention_s)

  const decide = useMutation({
    mutationFn: (decision: 'approve' | 'reject') => apiFetch<Job>(`/api/jobs/${jobId}/${decision}`, { method: 'POST' }),
    onSuccess: (_job, decision) => {
      void client.invalidateQueries({ queryKey: JOBS_KEY })
      toast(
        decision === 'approve'
          ? { title: 'Zadanie zatwierdzone', description: 'Wynik jest przygotowywany. Pobierzesz go z listy zadań.', tone: 'success' }
          : { title: 'Zadanie odrzucone', description: 'Wynik nie powstanie.', tone: 'info' },
      )
      navigate('/zadania')
    },
    onError: (error) => {
      setOpen(null)
      toast({ title: 'Nie zapisano decyzji', description: messageOf(error), tone: 'error' })
      void client.invalidateQueries({ queryKey: ['review', jobId], exact: true })
    },
  })

  return (
    <div className="decision-bar">
      <p className="decision-note" id="decyzja-uwaga">
        {tracking ? TRACKING_NOTE : `Po zatwierdzeniu oryginał zostaje w sejfie przez ${retention}, potem jest trwale usuwany.`}
      </p>
      <Button variant="danger" onClick={() => setOpen('reject')}>
        Odrzuć
      </Button>
      <Button
        variant="primary"
        disabled={tracking || saving}
        aria-describedby={tracking ? 'decyzja-uwaga' : undefined}
        onClick={() => setOpen('approve')}
      >
        Zatwierdź i eksportuj
      </Button>

      <Dialog
        open={open === 'approve'}
        onOpenChange={(value) => setOpen(value ? 'approve' : null)}
        title="Zatwierdzić i wyeksportować?"
        description="Wynik powstanie z masek i słów zaznaczonych w przeglądzie. Po zatwierdzeniu nie można już niczego poprawić."
        footer={
          <>
            <DialogClose asChild>
              <Button>Anuluj</Button>
            </DialogClose>
            <Button variant="primary" busy={decide.isPending} onClick={() => decide.mutate('approve')}>
              Zatwierdź i eksportuj
            </Button>
          </>
        }
      >
        <p>Wprowadzone korekty: {review.corrections}.</p>
        <p>Po zatwierdzeniu oryginał zostaje w sejfie przez {retention}, potem jest trwale usuwany.</p>
      </Dialog>

      <Dialog
        open={open === 'reject'}
        onOpenChange={(value) => setOpen(value ? 'reject' : null)}
        tone="danger"
        title="Odrzucić zadanie?"
        description="Odrzucone zadanie nie wygeneruje wyniku. Tej decyzji nie można cofnąć."
        footer={
          <>
            <DialogClose asChild>
              <Button>Anuluj</Button>
            </DialogClose>
            <Button variant="danger" busy={decide.isPending} onClick={() => decide.mutate('reject')}>
              Odrzuć zadanie
            </Button>
          </>
        }
      />
    </div>
  )
}
