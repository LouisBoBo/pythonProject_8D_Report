import { createRouter, createWebHistory } from 'vue-router'
import ReportList from '../views/ReportList.vue'
import ReportNew from '../views/ReportNew.vue'
import ReportEditor from '../views/ReportEditor.vue'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/', component: ReportList, meta: { title: '报告列表' } },
    { path: '/new', component: ReportNew, meta: { title: '新建 / 试跑' } },
    { path: '/reports/:id', component: ReportEditor, props: true, meta: { title: '报告编辑' } },
  ],
})

export default router
