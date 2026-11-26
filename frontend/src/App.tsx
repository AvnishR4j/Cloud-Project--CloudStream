import type { ReactNode } from 'react'
import { Navigate, Route, Routes, useLocation } from 'react-router-dom'
import { AppShell } from './components/AppShell'
import { Spinner } from './components/ui'
import { useAuth } from './lib/auth'
import SignIn from './pages/SignIn'
import Profile from './pages/student/Profile'
import StudentAssignment from './pages/student/StudentAssignment'
import StudentHome from './pages/student/StudentHome'
import TeacherOverview from './pages/teacher/TeacherOverview'
import Workspace from './pages/teacher/Workspace'
import Verify from './pages/Verify'
import type { Role } from './lib/types'

function Protected({ role, children }: { role: Role; children: ReactNode }) {
  const { me, loading } = useAuth()
  const location = useLocation()
  if (loading) return <FullPageSpinner />
  if (!me) return <Navigate to="/signin" state={{ from: location }} replace />
  if (me.role !== role) return <Navigate to="/" replace />
  return <AppShell>{children}</AppShell>
}

function FullPageSpinner() {
  return (
    <div className="flex min-h-screen items-center justify-center">
      <Spinner className="h-6 w-6" />
    </div>
  )
}

function Home() {
  const { me, loading } = useAuth()
  if (loading) return <FullPageSpinner />
  if (!me) return <Navigate to="/signin" replace />
  return <Navigate to={me.role === 'teacher' ? '/t' : '/s'} replace />
}

function VerifyRoute() {
  const { me, loading } = useAuth()
  if (loading) return <FullPageSpinner />
  return me ? <AppShell><Verify /></AppShell> : <Verify />
}

export default function App() {
  const { me } = useAuth()
  return (
    <Routes>
      <Route path="/" element={<Home />} />
      <Route path="/signin" element={me ? <Navigate to="/" replace /> : <SignIn />} />
      <Route path="/verify" element={<VerifyRoute />} />
      <Route path="/s" element={<Protected role="student"><StudentHome /></Protected>} />
      <Route path="/s/a/:assignmentId" element={<Protected role="student"><StudentAssignment /></Protected>} />
      <Route path="/s/profile" element={<Protected role="student"><Profile /></Protected>} />
      <Route path="/t" element={<Protected role="teacher"><TeacherOverview /></Protected>} />
      <Route path="/t/a/:assignmentId" element={<Protected role="teacher"><Workspace /></Protected>} />
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  )
}
