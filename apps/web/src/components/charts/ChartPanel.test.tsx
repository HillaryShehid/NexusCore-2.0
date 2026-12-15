import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import ChartPanel from './ChartPanel'

const series = [{ key: 'value', label: 'Count', color: '#5ff0d3' }]

describe('ChartPanel', () => {
  it('renders the stored values in the accessible table', () => {
    const { container } = render(
      <ChartPanel
        data={[
          { label: 'Mon', value: 3 },
          { label: 'Tue', value: 5 },
        ]}
        description="Counted from stored calls."
        emptyMessage="No calls yet."
        series={series}
        title="Calls by day"
        valueHeading="Day"
      />,
    )

    expect(container.querySelector('.chart-frame')).not.toBeNull()
    expect(
      screen.getByRole('table', { name: 'Calls by day' }),
    ).toBeInTheDocument()
    expect(screen.getByRole('row', { name: /mon 3/i })).toBeInTheDocument()
    expect(screen.getByRole('row', { name: /tue 5/i })).toBeInTheDocument()
    expect(screen.queryByText('No calls yet.')).not.toBeInTheDocument()
  })

  it('shows the empty state when every stored value is zero', () => {
    const { container } = render(
      <ChartPanel
        data={[{ label: 'Mon', value: 0 }]}
        description="Counted from stored calls."
        emptyMessage="No calls yet."
        series={series}
        title="Calls by day"
        valueHeading="Day"
      />,
    )

    expect(screen.getByText('No calls yet.')).toBeInTheDocument()
    expect(container.querySelector('.chart-frame')).toBeNull()
    expect(screen.queryByRole('table')).not.toBeInTheDocument()
  })

  it('formats values for money charts', () => {
    render(
      <ChartPanel
        data={[{ label: 'USD', revenue: 12.5 }]}
        description="Paid charges only."
        emptyMessage="No payments yet."
        formatValue={(value) => `$${value.toFixed(2)}`}
        series={[{ key: 'revenue', label: 'Money in', color: '#5ff0d3' }]}
        title="Money by currency"
        valueHeading="Currency"
      />,
    )

    expect(screen.getByRole('row', { name: /usd \$12\.50/i })).toBeInTheDocument()
  })
})
