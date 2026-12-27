import { Link } from 'react-router-dom'
import PageHeaderIcon from '../components/PageHeaderIcon'
import SettingsSections from '../components/SettingsSections'
import UltronGuardPanel from '../components/UltronGuardPanel'
import { settingsPage } from './destinations'

/** Account settings that are real today. Keys and alerts keep their own pages. */
function SettingsPage() {
  return (
    <section aria-labelledby="settings-title" className="section-page">
      <header className="section-hero" data-tour="settings">
        <PageHeaderIcon page={settingsPage} />
        <p className="eyebrow">System</p>
        <div className="section-title-row">
          <h1 className="section-heading" id="settings-title">
            Settings
          </h1>
          <span className="status-pill">Live · your account</span>
        </div>
        <p className="section-lede">
          Change the name shown in NexusCore and the personality Nexus uses in chat. The
          owner view reads every account and its chats. Provider keys and reminders stay
          on the pages built for them.
        </p>
      </header>

      <SettingsSections />

      <UltronGuardPanel />

      <section className="panel" aria-labelledby="other-controls">
        <div className="panel-head">
          <h2 className="panel-title" id="other-controls">
            Other controls
          </h2>
          <span className="panel-tag">Real pages</span>
        </div>
        <ul className="plain-list">
          <li>
            <Link className="inline-link" to="/router">
              Provider keys and routing
            </Link>
            : add a key, choose Fastest or Smartest, and add a custom OpenAI-compatible
            provider. This includes the FreeLLMAPI presets.
          </li>
          <li>
            Reminders and browser alerts: open the Nexus panel and choose Reminders. You
            can cancel a reminder, allow browser notifications, speak reminders aloud or
            turn on Ring my phone.
          </li>
          <li>
            <Link className="inline-link" to="/calls">
              Calls
            </Link>
            : add a business, log a call and set a follow-up date.
          </li>
          <li>
            <Link className="inline-link" to="/email">
              Email
            </Link>
            : draft and approve emails. Its Sending account panel holds the encrypted
            Resend API key or SMTP sign-in details and the From address.
          </li>
          <li>
            <Link className="inline-link" to="/messages">
              Messages
            </Link>{' '}
            and{' '}
            <Link className="inline-link" to="/team-chat">
              Team Chat
            </Link>
            : send a direct or shared thread and invite an account by email.
          </li>
        </ul>
        <p className="panel-note">
          These are the real settings panels. Email's sending account lives on the Email
          page.
        </p>
      </section>
    </section>
  )
}

export default SettingsPage
