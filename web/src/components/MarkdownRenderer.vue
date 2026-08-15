<script setup>
import { computed } from 'vue'
import markdownIt from 'markdown-it'

const md = markdownIt({
  html: false,
  linkify: false,
  typographer: false,
})

md.disable('image')

const props = defineProps({
  content: {
    type: String,
    default: '',
  },
})

const rendered = computed(() => md.render(props.content || ''))
</script>

<template>
  <!-- Raw HTML stays disabled because assistant output is untrusted dynamic content. -->
  <div class="markdown-body" v-html="rendered"></div>
</template>
