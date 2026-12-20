import { computed } from 'vue'
import { useMediaQuery } from '@vueuse/core'
import { useReducedMotion } from 'motion-v'

/**
 * Shared spring hover target for cards and interactive surfaces.
 *
 * `whileHover` is only supplied on fine pointers: touch devices raise hover on
 * tap, leaving the card stuck in its lifted state. Motion's own `reducedMotion`
 * stops transform animations, and checking it here also keeps the DOM clean
 * when the user has asked for less motion.
 */
export function useLiftMotion(lift = 3, scale = 1.003) {
  const reduceMotion = useReducedMotion()
  const finePointer = useMediaQuery('(hover: hover) and (pointer: fine)')
  const hover = computed(() => (
    finePointer.value && !reduceMotion.value
      ? { y: -lift, scale }
      : undefined
  ))
  const transition = {
    type: 'spring' as const,
    stiffness: 420,
    damping: 30,
    mass: 0.55,
  }
  return { hover, transition, reduceMotion }
}
