/**
 * Acceptance B1/B2 fixtures — the shapes the backend emits for a Cut & Fill
 * mine (`GET …/analysis/schedule-facts`, `POST …/analysis/fill-cycle-comparison`).
 * Round numbers written by hand: they are not the figures of any real mine.
 */
import type {
  AnalysisSources,
  FillCycleChoice,
  FillCycleComparisonPayload,
  FillCycleEconomics,
  FillCycleSide,
  SameMineCheck,
  ScheduleFacts,
  ScheduleFactsPayload,
} from '@/types/analysis'

export const SOURCES: AnalysisSources = {
  scenarioRevision: 'scn-1',
  networkRevision: 'net-1',
  productionRevision: 'prod-1',
  timelineRevision: 'tl-1',
  economicsRevision: 'eco-1',
}

export const V1_CHOICE: FillCycleChoice = {
  mode: 'PER_CUT_V1',
  preparationDaysPerCycle: null,
  maxCycleStrikeM: null,
}
export const V2_CHOICE: FillCycleChoice = {
  mode: 'PANEL_LIFT_V2',
  preparationDaysPerCycle: 5,
  maxCycleStrikeM: 60,
}

export function factsOf(mode: 'PER_CUT_V1' | 'PANEL_LIFT_V2'): ScheduleFacts {
  const v1 = mode === 'PER_CUT_V1'
  const end = v1 ? 3000 : 1400
  return {
    taskCounts: {
      BACKFILL: 40,
      CURE_BACKFILL: v1 ? 40 : 10,
      DEVELOP_CROSSCUT: 8,
      DEVELOP_RAMP: 4,
      MUCKING: 40,
      STOPE_PREPARATION: v1 ? 40 : 10,
      STOPING: 40,
    },
    milestones: {
      startDay: 0,
      firstProductionDay: 400,
      lastDevelopmentDay: 1000,
      lastStopingDay: end - 40,
      lastMuckingDay: end - 30,
      lastBackfillDay: end - 7,
      lastCureDay: end,
      endDay: end,
      durationDays: end,
    },
    criticalPath: {
      targetTaskId: 'TASK:CURE:CUT:LAST',
      taskCount: v1 ? 105 : 65,
      daysByTaskType: {
        BACKFILL: 300,
        CURE_BACKFILL: v1 ? 1400 : 350,
        DEVELOP_CROSSCUT: 0,
        DEVELOP_RAMP: 390,
        MUCKING: 200,
        STOPE_PREPARATION: v1 ? 600 : 50,
        STOPING: 110,
      },
      taskDays: end,
      gapDays: 0,
      tiedChoices: 0,
      reconciles: true,
    },
    fillCycles: {
      mode,
      blockCount: 2,
      panelCount: 5,
      liftCount: 4,
      cutCount: 40,
      fillCycleCount: v1 ? 40 : 10,
      cementedFillCycleCount: v1 ? 8 : 2,
      preparation: [{ days: v1 ? 15 : 5, count: v1 ? 40 : 10, cemented: null }],
      cure: [
        { days: 7, count: v1 ? 32 : 8, cemented: false },
        { days: 28, count: v1 ? 8 : 2, cemented: true },
      ],
      preparationDaysPerCycle: v1 ? null : 5,
      maxCycleStrikeM: v1 ? null : 60,
      maxCycleStrikeLength: v1 ? null : 60,
      concurrency: {
        declaredLimit: 2,
        peakOccupiedPanels: 2,
        peakOccupiedDay: 410,
        peakStopingPanels: 2,
        peakStopingDay: 425,
        occupiedPanelDays: v1 ? 5200 : 2000,
        stopingPanelDays: 640,
        occupiedCounts: ['STOPE_PREPARATION', 'STOPING', 'MUCKING', 'BACKFILL', 'CURE_BACKFILL'],
        stopingCounts: ['STOPING'],
        intervalRule: 'HALF_OPEN_START_INCLUSIVE',
      },
    },
  }
}

export function factsPayload(over: Partial<ScheduleFactsPayload> = {}): ScheduleFactsPayload {
  return {
    status: 'SUCCESS',
    sources: SOURCES,
    identity: 'identity-1',
    availability: 'AVAILABLE',
    reason: null,
    facts: factsOf('PER_CUT_V1'),
    schedule: 'STORED_BASELINE',
    ...over,
  }
}

export const LONGHOLE_FACTS: ScheduleFacts = {
  ...factsOf('PER_CUT_V1'),
  taskCounts: { DEVELOP_RAMP: 4, MUCKING: 6, STOPE_PREPARATION: 6, STOPING: 6 },
  milestones: {
    startDay: 0,
    firstProductionDay: 300,
    lastDevelopmentDay: 250,
    lastStopingDay: 800,
    lastMuckingDay: 820,
    lastBackfillDay: null,
    lastCureDay: null,
    endDay: 820,
    durationDays: 820,
  },
  fillCycles: null,
}

const economics = (npv: number, net: number, fixed: number): FillCycleEconomics => ({
  availability: 'AVAILABLE',
  reason: null,
  currencyCode: 'USD',
  planningNpv: npv,
  undiscountedNetCashflow: net,
  fixedOperatingCost: fixed,
  discountedFixedOperatingCost: fixed / 2,
  totalCost: 9_000_000,
  totalRevenue: 12_000_000,
})

export function sideOf(
  origin: 'STORED' | 'IN_MEMORY',
  choice: FillCycleChoice,
  money: FillCycleEconomics | null,
): FillCycleSide {
  return {
    origin,
    fillCycle: choice,
    status: 'SUCCESS',
    failureReason: null,
    facts: factsOf(choice.mode),
    productionTonnes: 64_000,
    backfillM3: 22_000,
    cementedBackfillM3: 4_400,
    economics: money,
  }
}

export const SAME_MINE: SameMineCheck = {
  equivalent: true,
  cutIds: true,
  cutGeometry: true,
  cutTonnes: true,
  backfillVolumes: true,
  backfillCemented: true,
  panelsAndLifts: true,
  developmentTasks: true,
  differences: [],
}

/** stored PER_CUT_V1 beside PANEL_LIFT_V2 (5 d, 60 m) */
export function comparison(
  over: Partial<FillCycleComparisonPayload> = {},
): FillCycleComparisonPayload {
  return {
    status: 'SUCCESS',
    sources: SOURCES,
    identity: 'identity-1',
    availability: 'AVAILABLE',
    reason: null,
    baselineReproduced: true,
    baseline: sideOf('STORED', V1_CHOICE, economics(-1_600_000, -6_000_000, 3_000_000)),
    alternative: sideOf('IN_MEMORY', V2_CHOICE, economics(-1_300_000, -4_400_000, 1_400_000)),
    sameMine: SAME_MINE,
    differences: {
      endDay: -1600,
      firstProductionDay: 0,
      lastDevelopmentDay: 0,
      fillCycleCount: -30,
      criticalPathDays: { CURE_BACKFILL: -1050, STOPE_PREPARATION: -550 },
      preparationDays: -550,
      cureDays: -1050,
      planningNpv: 300_000,
      undiscountedNetCashflow: 1_600_000,
      fixedOperatingCost: -1_600_000,
      planningNpvFromFixedCost: 120_000,
      planningNpvFromTiming: 180_000,
    },
    persisted: false,
    ...over,
  }
}
