import { useCallback, useEffect, useReducer, useRef, useState } from 'react'
import { FileUpload, type UploadSnapshot, type UploadState } from './uploader'

const ACTIVE = new Set(['uploading', 'verifying'])

/**
 * Kolejka wysyłek strony: pliki idą po jednym, żeby pierwszy był gotowy jak najszybciej.
 * Wyjście ze strony wstrzymuje wysyłanie (wznowienie przez ponowne wskazanie pliku).
 */
const ANNOUNCED: Partial<Record<UploadState, string>> = {
  ready: 'sprawdzony',
  rejected: 'odrzucony',
  failed: 'wysyłanie przerwane',
}

export function useUploads() {
  const [uploads, setUploads] = useState<FileUpload[]>([])
  const [announcement, setAnnouncement] = useState('')
  const [, rerender] = useReducer((n: number) => n + 1, 0)
  const unsubscribes = useRef(new Map<FileUpload, () => void>())

  const add = useCallback((files: File[]) => {
    const created = files.map((file) => new FileUpload(file))
    for (const upload of created) {
      let previous = upload.snapshot.state
      const listener = (snapshot: UploadSnapshot) => {
        const said = ANNOUNCED[snapshot.state]
        if (said && snapshot.state !== previous) {
          setAnnouncement(`${snapshot.name}: ${said}${snapshot.error ? `. ${snapshot.error}` : ''}`)
        }
        previous = snapshot.state
        rerender()
      }
      unsubscribes.current.set(upload, upload.subscribe(listener))
    }
    setUploads((current) => [...current, ...created])
  }, [])

  const detach = useCallback((removed: FileUpload[]) => {
    for (const upload of removed) {
      unsubscribes.current.get(upload)?.()
      unsubscribes.current.delete(upload)
    }
    setUploads((current) => current.filter((upload) => !removed.includes(upload)))
  }, [])

  const remove = useCallback(
    async (upload: FileUpload) => {
      await upload.remove()
      detach([upload])
    },
    [detach],
  )

  const snapshots = uploads.map((upload) => upload.snapshot)
  const busy = snapshots.some((snapshot) => ACTIVE.has(snapshot.state))
  const next = busy ? undefined : uploads.find((upload) => upload.snapshot.state === 'waiting')
  useEffect(() => {
    if (next) void next.start()
  }, [next])

  useEffect(() => {
    const subscriptions = unsubscribes.current
    return () => {
      for (const [upload, unsubscribe] of subscriptions) {
        unsubscribe()
        upload.pause()
      }
      subscriptions.clear()
    }
  }, [])

  return { uploads, snapshots, announcement, add, remove, detach }
}
