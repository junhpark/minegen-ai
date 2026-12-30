/**
 * Phase 24D — the experiment read-outs round a backend number exactly as the
 * Analysis read-outs do. They are written twice on purpose (the experiment
 * chunk shares no module with the charting chunk), so the two are held equal
 * here; and nothing of `experiments/` reaches into a screen module of another
 * chunk.
 */
import { readdirSync, readFileSync } from 'node:fs'
import { join } from 'node:path'
import { describe, expect, it } from 'vitest'
import * as analysis from '@/components/panels/analysisFormat'
import {
  bytesText,
  daysText,
  factorCell,
  fmt1,
  fmt2,
  gradientText,
  metricUnit,
  npvDeltaText,
  npvText,
  signedDaysText,
  tickText,
  timeText,
} from './readouts'

const VALUES = [
  0, 1, -1, 0.004, 0.005, 12.345, -12.345, 1234.5, 697172.9880322252, -26.2225978, 1e9,
]

describe('the read-outs', () => {
  it('round as the Analysis read-outs round', () => {
    for (const value of VALUES) {
      expect(fmt1(value)).toBe(analysis.fmt1(value))
      expect(fmt2(value)).toBe(analysis.fmt2(value))
      expect(daysText(value)).toBe(analysis.days(value))
      for (const code of ['USD', null]) {
        expect(npvText(value, code)).toBe(analysis.money(value, code))
        expect(npvDeltaText(value, code)).toBe(analysis.signedMoney(value, code))
      }
    }
    for (const missing of [null, undefined]) {
      expect(fmt1(missing)).toBe(analysis.fmt1(missing))
      expect(npvText(missing, 'USD')).toBe(analysis.money(missing, 'USD'))
      expect(npvDeltaText(missing, 'USD')).toBe(analysis.signedMoney(missing, 'USD'))
      expect(daysText(missing)).toBe(analysis.days(missing))
    }
  })

  it('say a sign, a unit and a missing value in words a reader cannot misread', () => {
    expect(signedDaysText(62.74829355431376)).toBe('+62.75 d')
    expect(signedDaysText(-8.4220661)).toBe('−8.42 d')
    expect(signedDaysText(null)).toBe('—')
    expect(npvDeltaText(-11967325.629638374, 'USD')).toBe('−USD 11,967,326')
    expect(npvDeltaText(0, 'USD')).toBe('±USD 0')
    expect(gradientText(0.12)).toBe('12 %')
    expect(gradientText(null)).toBe('—')
    expect(factorCell(1.2)).toBe('1.2×')
    expect(factorCell(undefined)).toBe('—')
    expect(timeText('2026-12-29T16:07:58.123456Z')).toBe('2026-12-29 16:07:58Z')
    expect(bytesText(16049106)).toBe('15.31 MB')
    expect(bytesText(2398)).toBe('2.34 kB')
    // two ticks are never written alike
    expect([0.697, 0.6972, 0.6974].map((v) => tickText(v, 0.0002))).toEqual([
      '0.6970',
      '0.6972',
      '0.6974',
    ])
    expect(tickText(480, 10)).toBe('480')
    expect(tickText(170.5, 0.5)).toBe('170.5')
    // independent review (24E) F1: a step of 2.5 is written with one decimal,
    // whatever its size — without it, lines at 157.5 | 160 | 162.5 | 165 read
    // 158 | 160 | 163 | 165
    expect([157.5, 160, 162.5, 165].map((v) => tickText(v, 2.5))).toEqual([
      '157.5',
      '160.0',
      '162.5',
      '165.0',
    ])
    expect([0, 0.25, 0.5, 0.75].map((v) => tickText(v, 0.25))).toEqual([
      '0.00',
      '0.25',
      '0.50',
      '0.75',
    ])
    expect(tickText(1250, 250)).toBe('1,250')
    expect(tickText(12.5, 2.5)).toBe('12.5')
    expect(tickText(0.3, 0.1 + 0.2 - 0.2)).toBe('0.3') // a step with rounding noise in it
    expect(tickText(5, 0)).toBe('5')
    expect(metricUnit('planningNpv', 'USD')).toBe('million USD')
    expect(metricUnit('mineDurationDays', 'USD')).toBe('days')
  })
})

describe('the chunk of the experiment workspace', () => {
  it('imports nothing from a screen module of another chunk', () => {
    const allowed =
      /^(@\/(api|i18n|stores|types|utils)\/|\.\/|react$|react-dom|@tanstack\/react-query$|zustand$)/
    for (const name of readdirSync(__dirname)) {
      if (!/\.tsx?$/.test(name) || name.includes('.test.')) continue
      const text = readFileSync(join(__dirname, name), 'utf8')
      const imported = [...text.matchAll(/from '([^']+)'/g)].map((m) => m[1] ?? '')
      for (const specifier of imported)
        expect(allowed.test(specifier), `${name}: ${specifier}`).toBe(true)
    }
  })
})
