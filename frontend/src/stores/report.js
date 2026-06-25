import { defineStore } from 'pinia'
import { ref } from 'vue'

export const useReportStore = defineStore('report', () => {
  const content = ref(null)
  const saving = ref(false)
  const generating = ref(false)
  const dirty = ref(false)

  function setContent(data) {
    content.value = data
    dirty.value = false
  }

  function markDirty() {
    dirty.value = true
  }

  return { content, saving, generating, dirty, setContent, markDirty }
})
