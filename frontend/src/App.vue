<template>
  <el-container class="layout">
    <el-header class="header">
      <div class="brand">
        <span class="brand-mark">8D</span>
        <div class="brand-text">
          <strong>PCB 品质 8D</strong>
          <span>报告生成系统</span>
        </div>
      </div>
      <el-menu mode="horizontal" :ellipsis="false" router :default-active="activePath">
        <el-menu-item index="/">报告列表</el-menu-item>
        <el-menu-item index="/new">新建 / 试跑</el-menu-item>
      </el-menu>
      <div class="status">
        <span class="dot" :class="healthClass" />
        <span>{{ healthLabel }}</span>
        <span v-if="healthEnv" class="env">{{ healthEnv }}</span>
      </div>
    </el-header>
    <el-main>
      <router-view />
    </el-main>
  </el-container>
</template>

<script setup>
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { useRoute } from 'vue-router'
import { checkHealth } from './api'

const route = useRoute()
const activePath = computed(() => (route.path.startsWith('/reports/') ? '/' : route.path))

const healthOk = ref(null)
const healthEnv = ref('')
let timer = null

const healthClass = computed(() => {
  if (healthOk.value === true) return 'ok'
  if (healthOk.value === false) return 'bad'
  return 'pending'
})
const healthLabel = computed(() => {
  if (healthOk.value === true) return 'API 已连接'
  if (healthOk.value === false) return 'API 未启动'
  return '检测中…'
})

async function ping() {
  try {
    const data = await checkHealth()
    healthOk.value = data?.status === 'ok'
    healthEnv.value = data?.env || ''
  } catch {
    healthOk.value = false
    healthEnv.value = ''
  }
}

onMounted(() => {
  ping()
  timer = setInterval(ping, 15000)
})
onUnmounted(() => clearInterval(timer))
</script>

<style>
* { box-sizing: border-box; }
html.dark {
  color-scheme: dark;
}
body {
  margin: 0;
  background: #0f1419;
  color: #e6edf3;
  font-family: "IBM Plex Sans", "Segoe UI", "PingFang SC", "Microsoft YaHei", sans-serif;
}
.layout { min-height: 100vh; }
.header {
  display: flex;
  align-items: center;
  gap: 20px;
  background: #161b22;
  border-bottom: 1px solid #30363d;
  height: 56px !important;
}
.brand {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-shrink: 0;
}
.brand-mark {
  width: 34px;
  height: 34px;
  border-radius: 8px;
  display: grid;
  place-items: center;
  background: linear-gradient(145deg, #1f6feb, #238636);
  color: #fff;
  font-weight: 700;
  font-size: 13px;
  letter-spacing: 0.02em;
}
.brand-text {
  display: flex;
  flex-direction: column;
  line-height: 1.15;
  font-size: 12px;
  color: #8b949e;
}
.brand-text strong {
  color: #e6edf3;
  font-size: 14px;
}
.el-header {
  --el-menu-bg-color: transparent;
  --el-menu-text-color: #c9d1d9;
  --el-menu-hover-bg-color: #21262d;
  --el-menu-active-color: #58a6ff;
}
.el-menu--horizontal {
  border-bottom: none !important;
  flex: 1;
  background: transparent;
}
.el-main { background: #0f1419; }
.status {
  display: flex;
  align-items: center;
  gap: 8px;
  color: #8b949e;
  font-size: 12px;
  white-space: nowrap;
  margin-left: auto;
}
.dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: #6e7681;
}
.dot.ok { background: #3fb950; box-shadow: 0 0 0 3px rgba(63, 185, 80, 0.2); }
.dot.bad { background: #f85149; box-shadow: 0 0 0 3px rgba(248, 81, 73, 0.2); }
.dot.pending { background: #d29922; }
.env {
  padding: 2px 8px;
  border-radius: 999px;
  border: 1px solid #30363d;
  color: #c9d1d9;
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
}
</style>
