<template>
  <el-container class="layout">
    <el-header class="header">
      <div class="brand">PCB 品质 8D 报告生成系统</div>
      <el-menu mode="horizontal" :ellipsis="false" router :default-active="route.path">
        <el-menu-item index="/">报告列表</el-menu-item>
        <el-menu-item index="/new">新建报告</el-menu-item>
      </el-menu>
    </el-header>
    <el-main>
      <router-view />
    </el-main>
  </el-container>
</template>

<script setup>
import { useRoute } from 'vue-router'
const route = useRoute()
</script>

<style>
* { box-sizing: border-box; }
body { margin: 0; background: #0f1419; color: #e6edf3; font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif; }
.layout { min-height: 100vh; }
.header { display: flex; align-items: center; gap: 24px; background: #161b22; border-bottom: 1px solid #30363d; }
.brand { font-weight: 600; white-space: nowrap; }
.el-header { --el-menu-bg-color: transparent; --el-menu-text-color: #c9d1d9; --el-menu-hover-bg-color: #21262d; }
.el-main { background: #0f1419; }
</style>
