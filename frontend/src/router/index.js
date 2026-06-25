import { createRouter, createWebHistory } from 'vue-router'
import ReportList from '../views/ReportList.vue'
import ReportNew from '../views/ReportNew.vue'
import ReportEditor from '../views/ReportEditor.vue'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/', component: ReportList },
    { path: '/new', component: ReportNew },
    { path: '/reports/:id', component: ReportEditor, props: true },
  ],
})

export default router
