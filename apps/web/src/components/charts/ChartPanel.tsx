import { useId } from 'react'
import { Bar } from './bar'
import { BarChart } from './bar-chart'
import { BarXAxis } from './bar-x-axis'
import { Grid } from './grid'
import { ChartTooltip } from './tooltip'

export type ChartSeries = {
  key: string
  label: string
  color: string
}

export type ChartRow = {
  label: string
  /** Full name for the accessible table when the chart label is short. */
  tableLabel?: string
  [key: string]: string | number | undefined
}

export type ChartPanelProps = {
  title: string
  description: string
  data: ChartRow[]
  series: ChartSeries[]
  emptyMessage: string
  valueHeading?: string
  formatValue?: (value: number, row: ChartRow, key: string) => string
}

function defaultFormat(value: number): string {
  return String(value)
}

/**
 * A dark bar chart built from Bklit UI (MIT). The chart is decorative; the
 * visually hidden table below it is the accessible copy of the same values.
 */
export default function ChartPanel({
  title,
  description,
  data,
  series,
  emptyMessage,
  valueHeading = 'Item',
  formatValue = defaultFormat,
}: ChartPanelProps) {
  const titleId = useId()
  const hasData =
    data.length > 0 &&
    data.some((row) => series.some((item) => Number(row[item.key]) > 0))

  return (
    <section aria-labelledby={titleId} className="panel chart-panel">
      <div className="panel-head">
        <h2 className="panel-title" id={titleId}>
          {title}
        </h2>
        <span className="panel-tag">Stored data</span>
      </div>
      <p className="panel-note chart-note">{description}</p>

      {hasData ? (
        <>
          <div aria-hidden="true" className="chart-frame">
            <BarChart
              animationDuration={0}
              barGap={0.5}
              className="chart-frame-inner"
              data={data}
              margin={{ top: 24, right: 16, bottom: 40, left: 16 }}
              xDataKey="label"
              yDomainTween={false}
            >
              <Grid
                horizontal
                numTicksRows={4}
                stroke="var(--chart-grid)"
                strokeDasharray="3 6"
              />
              {series.map((item) => (
                <Bar
                  animate={false}
                  dataKey={item.key}
                  fill={item.color}
                  key={item.key}
                  lineCap="round"
                />
              ))}
              <BarXAxis maxLabels={{ base: 4, md: 8 }} />
              <ChartTooltip
                animateSize={false}
                damping={0}
                rows={(point) =>
                  series.map((item) => ({
                    color: item.color,
                    label: item.label,
                    value: formatValue(
                      Number(point[item.key] ?? 0),
                      point as ChartRow,
                      item.key,
                    ),
                  }))
                }
              />
            </BarChart>
          </div>

          <table className="visually-hidden">
            <caption>{title}</caption>
            <thead>
              <tr>
                <th scope="col">{valueHeading}</th>
                {series.map((item) => (
                  <th key={item.key} scope="col">
                    {item.label}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {data.map((row, index) => (
                <tr key={`${row.label}-${index}`}>
                  <th scope="row">{row.tableLabel ?? row.label}</th>
                  {series.map((item) => (
                    <td key={item.key}>
                      {formatValue(Number(row[item.key] ?? 0), row, item.key)}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </>
      ) : (
        <p className="empty-state">{emptyMessage}</p>
      )}
    </section>
  )
}
