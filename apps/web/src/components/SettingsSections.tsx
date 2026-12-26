import { useAuth } from '../lib/auth'
import AccountPanel from './AccountPanel'
import AccountSafetyPanel from './AccountSafetyPanel'
import AdminPanel from './AdminPanel'
import BackgroundJobsPanel from './BackgroundJobsPanel'
import FixProposalsPanel from './FixProposalsPanel'
import LinkAllSettingsPanel from './LinkAllSettingsPanel'
import LiteModePanel from './LiteModePanel'

/** The real settings blocks. The owner view stays hidden for other accounts. */
function SettingsSections() {
  const { session } = useAuth()
  return (
    <>
      <AccountPanel />
      <AccountSafetyPanel />
      <LiteModePanel />
      <BackgroundJobsPanel />
      <LinkAllSettingsPanel />
      {session.user?.is_admin && <FixProposalsPanel />}
      {session.user?.is_admin && <AdminPanel />}
    </>
  )
}

export default SettingsSections
