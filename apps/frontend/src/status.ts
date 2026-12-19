/**
 * The app-wide status line: errors from page loads and actions.
 *
 * One module-level message, shown by the status bar in the footer,
 * so that a message never pushes or covers page content.
 */
import { ref } from 'vue'

const message = ref<string | null>(null)

/** Access the status line from any component. */
export function useStatus() {
  return {
    /** Current error message, or null when there is none. */
    message,
    /** Show *text* as the current error. */
    showError(text: string) {
      message.value = text
    },
    /** Remove the current message. */
    clear() {
      message.value = null
    },
  }
}
