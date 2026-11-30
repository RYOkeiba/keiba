import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// base './' : どのパスに置いても(file://やサブパスでも)アセットとdashboard_data.jsonを相対で読む
export default defineConfig({ base: './', plugins: [react()] })
