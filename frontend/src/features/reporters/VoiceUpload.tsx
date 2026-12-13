import { useMutation, useQueryClient } from '@tanstack/react-query'
import { Mic } from 'lucide-react'
import { useId } from 'react'
import { reporters } from '../../api/endpoints'
import type { Reporter } from '../../api/types'
import { Spinner } from '../../ui/Spinner'
import { useToast } from '../../ui/Toast'
import { VOICE_ACCEPT, VOICE_HINT, toBase64, voiceProblem } from './photos'
import styles from './ReportersPage.module.css'

/** Dodanie albo wymiana próbki głosu istniejącego profilu (``PUT /api/reporters/{id}/voice``). */
export function VoiceUpload({ reporter }: { reporter: Reporter }) {
  const client = useQueryClient()
  const notify = useToast()
  const id = useId()

  const upload = useMutation({
    mutationFn: async (file: File) => reporters.setVoice(reporter.id, await toBase64(file)),
    onSuccess: (updated) => {
      client.setQueryData<Reporter[]>(['reporters'], (old) => old?.map((r) => (r.id === updated.id ? updated : r)))
      notify(`Zapisano próbkę głosu: ${updated.name}.`, 'success')
    },
    onError: (error) => notify(error.message, 'error'),
  })

  if (upload.isPending) return <Spinner size={16} label={`Przetwarzanie próbki głosu: ${reporter.name}`} />

  return (
    <span className={`${styles.pick} ${styles.voiceUpload}`}>
      <label htmlFor={id} className={styles.browse} title={VOICE_HINT}>
        <Mic aria-hidden="true" size={14} /> {reporter.has_voice ? 'Zmień próbkę' : 'Dodaj próbkę'}{' '}
        <span className="visually-hidden">{`głosu: ${reporter.name}`}</span>
      </label>
      <input
        id={id}
        type="file"
        accept={VOICE_ACCEPT}
        className="visually-hidden"
        onChange={(e) => {
          const file = e.target.files?.[0]
          e.target.value = ''
          if (!file) return
          const problem = voiceProblem(file)
          if (problem) notify(problem, 'error')
          else upload.mutate(file)
        }}
      />
    </span>
  )
}
