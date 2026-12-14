import SettingsSections from '../components/SettingsSections'
import type { ModuleDef } from './modules'

function ModulePage({ module }: { module: ModuleDef }) {
  return (
    <section aria-labelledby="module-title" className="section-page">
      <header className="section-hero">
        <span aria-hidden="true" className="section-watermark">
          {module.icon}
        </span>
        <p className="eyebrow">{module.group}</p>
        <div className="section-title-row">
          <h1 className="section-heading" id="module-title">
            {module.title}
          </h1>
          <span className="status-pill">UI shell · no data source</span>
        </div>
        <p className="section-lede">{module.purpose}</p>
      </header>

      {module.path === '/settings' && <SettingsSections />}

      <section aria-label={`${module.label} summary`} className="stat-row">
        {module.kpis.map((kpi) => (
          <article className="stat-card" key={kpi}>
            <p className="stat-label">{kpi}</p>
            <p className="stat-value">—</p>
            <p className="stat-foot">No data source</p>
          </article>
        ))}
      </section>

      <section className="panel" aria-labelledby="module-records">
        <div className="panel-head">
          <h2 className="panel-title" id="module-records">
            {module.label} records
          </h2>
          <span className="panel-tag">Not connected</span>
        </div>
        <table className="data-table">
          <caption className="visually-hidden">
            {module.label} records. No data source is connected.
          </caption>
          <thead>
            <tr>
              {module.columns.map((column) => (
                <th key={column} scope="col">
                  {column}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            <tr>
              <td className="data-table-empty" colSpan={module.columns.length}>
                No records. {module.label} is not connected to a data source, so this table stays
                empty rather than showing example rows.
              </td>
            </tr>
          </tbody>
        </table>
      </section>

      <div className="dash-grid">
        <section className="panel">
          <div className="panel-head">
            <h2 className="panel-title">What this will track</h2>
          </div>
          <ul className="plain-list">
            {module.tracks.map((track) => (
              <li key={track}>{track}</li>
            ))}
          </ul>
        </section>

        <section className="panel">
          <div className="panel-head">
            <h2 className="panel-title">Planned workflow</h2>
            <span className="panel-tag">Not implemented</span>
          </div>
          <ol className="roadmap-list">
            {module.planned.map((step, index) => (
              <li key={step}>
                <span className="roadmap-index">0{index + 1}</span>
                <p>{step}</p>
              </li>
            ))}
          </ol>
        </section>
      </div>
    </section>
  )
}

export default ModulePage
