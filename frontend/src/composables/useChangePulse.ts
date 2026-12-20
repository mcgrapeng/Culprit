import { onUnmounted, ref, watch, type WatchSource } from 'vue'

/**
 * A short-lived flag fired when a watched value changes after its first value.
 *
 * Initial data loads are skipped: the page is already arriving, and pulsing the
 * first number would compete with the page transition. A later refresh that
 * changes the value gets one visible pulse so the reader notices the new
 * number.
 */
export function useChangePulse<T>(source: WatchSource<T>, duration = 720) {
  const active = ref(false)
  let timer: ReturnType<typeof setTimeout> | undefined

  watch(source, (next, prev) => {
    if (next === prev || next === null || next === undefined) return
    // A value arriving from "nothing" is the initial data load, not a change.
    if (prev === null || prev === undefined) return
    active.value = true
    clearTimeout(timer)
    timer = setTimeout(() => {
      active.value = false
      timer = undefined
    }, duration)
  })

  onUnmounted(() => {
    clearTimeout(timer)
  })

  return active
}
