<script setup lang="ts">
import { ref, watch, nextTick, onMounted } from "vue";
import Icon from "@/components/ui/Icon.vue";

/**
 * A note edited where it's shown, so the keyboard scrolls it into view and there's
 * never a second copy of it on screen. The ✕ clears it, since template notes
 * usually get replaced rather than added to.
 */
const props = defineProps<{ modelValue: string; label: string }>();
const emit = defineEmits<{ "update:modelValue": [value: string] }>();

const input = ref<HTMLTextAreaElement | null>(null);

// One line until it needs more
function grow() {
  const el = input.value;
  if (!el) return;
  el.style.height = "auto";
  el.style.height = `${el.scrollHeight}px`;
}
watch(
  () => props.modelValue,
  () => nextTick(grow),
);
onMounted(grow);

function focus() {
  input.value?.focus();
}

function clear() {
  emit("update:modelValue", "");
  // Inside the tap, so iOS opens the keyboard for the new note
  focus();
}

defineExpose({ focus });
</script>

<template>
  <div class="note" :class="{ 'is-filled': modelValue }">
    <label class="note-field">
      <Icon name="pencil" size="sm" />
      <span class="note-body">
        <small v-if="modelValue" aria-hidden="true">{{ label }}</small>
        <textarea
          ref="input"
          :value="modelValue"
          rows="1"
          :aria-label="label"
          :placeholder="`${label}…`"
          @input="emit('update:modelValue', ($event.target as HTMLTextAreaElement).value)"
        />
      </span>
    </label>
    <button v-if="modelValue" type="button" class="note-clear" :aria-label="`Clear ${label}`" @click="clear">
      <Icon name="x" size="sm" />
    </button>
  </div>
</template>

<style scoped>
.note {
  position: relative;
  margin-top: 10px;
}
.note-field {
  display: flex;
  gap: 8px;
  align-items: flex-start;
  min-height: 44px;
  padding: 10px 12px;
  border: 1.5px dashed #b4b6b2;
  border-radius: var(--r);
  color: var(--muted);
}
.is-filled .note-field {
  border: 1.5px solid var(--k);
  background: var(--card);
  color: var(--k);
  /* Room for the ✕ */
  padding-right: 44px;
}
.note-field:focus-within {
  border-style: solid;
  border-color: var(--k);
  box-shadow: 0 0 0 1px var(--k);
  background: var(--card);
}
.note-body {
  flex: 1;
  min-width: 0;
  display: grid;
}
.note small {
  color: var(--muted);
  font-size: 12px;
}
.note textarea {
  display: block;
  width: 100%;
  min-height: 0;
  padding: 0;
  border: 0;
  background: transparent;
  color: var(--k);
  font-size: 16px; /* keeps iOS from zooming */
  line-height: 1.4;
  resize: none;
  overflow: hidden;
  outline: none;
}
.note textarea::placeholder {
  color: var(--muted);
}
.note-clear {
  position: absolute;
  top: 0;
  right: 0;
  display: grid;
  place-items: center;
  width: 44px;
  height: 44px;
  color: var(--muted);
}
</style>
