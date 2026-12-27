import SiteBuilder from '../components/SiteBuilder'
import DesignSkillPanel from '../components/DesignSkillPanel'

export default function BuilderPage() {
  return (
    <>
      <SiteBuilder mode="builder" />
      <div className="section-page pt-0">
        <DesignSkillPanel />
      </div>
    </>
  )
}
