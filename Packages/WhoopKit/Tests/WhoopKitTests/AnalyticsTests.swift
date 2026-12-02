import XCTest
@testable import WhoopKit

final class AnalyticsTests: XCTestCase {

    let day0 = 1_767_225_600 // 2026-01-01 00:00 UTC

    func makeDay(_ gen: inout SyntheticGenerator, dayStart: Int, rhr: Double = 52, rmssd: Double = 70,
                 workout: Bool = true) -> [StrapSample] {
        let plan = SyntheticGenerator.DayPlan(bedtime: dayStart - 2 * 3600 + 1800, wake: dayStart + 7 * 3600,
                                              restingHR: rhr, rmssd: rmssd,
                                              workout: workout ? (dayStart + 18 * 3600, 60, 0.72) : nil)
        return gen.samples(from: dayStart - 6 * 3600, to: dayStart + 20 * 3600, plan: plan)
    }

    func testHRVOnCleanSeries() {
        let rr = (0..<300).map { i in 1000 + 40 * sin(Double(i) * 0.9) }
        let r = HRV.compute(rr)!
        XCTAssertEqual(r.rmssd, 24.6, accuracy: 0.5)
        XCTAssertLessThan(r.artifactRate, 0.01)
        // ectopic beat removal
        var bad = rr; bad[100] = 400; bad[200] = 1900
        XCTAssertGreaterThan(HRV.compute(bad)!.artifactRate, 0)
    }

    func testRespiratoryRateFromRSA() {
        // 15 breaths/min modulation (0.25 Hz)
        var rr: [Double] = []
        var t = 0.0
        while t < 300 {
            let v = 1000 + 50 * sin(2 * .pi * 0.25 * t)
            rr.append(v); t += v / 1000
        }
        let r = Respiratory.rate(rr: rr)!
        XCTAssertEqual(r, 15, accuracy: 0.8)
    }

    func testSleepDetectionAndStaging() {
        var gen = SyntheticGenerator(seed: 7)
        let samples = makeDay(&gen, dayStart: day0)
        let epochs = Epochs.build(samples)
        let sessions = SleepAnalyzer.detect(epochs)
        let main = sessions.first { !$0.isNap }
        XCTAssertNotNil(main)
        guard let s = main else { return }
        let trueBed = day0 - 2 * 3600 + 1800, trueWake = day0 + 7 * 3600
        XCTAssertLessThan(abs(s.start - trueBed), 45 * 60, "onset error")
        XCTAssertLessThan(abs(s.end - trueWake), 45 * 60, "wake error")
        XCTAssertGreaterThan(s.minutes(.deep), 20)
        XCTAssertGreaterThan(s.minutes(.rem), 20)
        XCTAssertNotNil(s.restingHR)
        XCTAssertNotNil(s.hrvRMSSD)
        if let rr = s.respiratoryRate { XCTAssertEqual(rr, 14.4, accuracy: 2.5) }
        print("sleep", s.minutesAsleep, "deep", s.minutes(.deep), "rem", s.minutes(.rem), "light", s.minutes(.light),
              "awake", s.minutes(.awake), "rhr", s.restingHR ?? -1, "hrv", s.hrvRMSSD ?? -1, "resp", s.respiratoryRate ?? -1,
              "spo2", s.spo2Estimate ?? -1)
    }

    func testStrainScale() {
        let p = PhysioProfile(sex: .male, age: 30, weightKg: 75, heightCm: 178)
        // 60 minutes at 72 % HRR
        let rhr = 52.0
        let hr = rhr + 0.72 * (p.hrMax - rhr)
        let s = (0..<3600).map { StrapSample(ts: $0, bpm: UInt8(hr), rr: []) }
        let r = Strain.compute(s, profile: p, restingHR: rhr)
        XCTAssertGreaterThan(r.strain, 12)
        XCTAssertLessThan(r.strain, 18)
        XCTAssertGreaterThan(r.activeKcal, 400)
        XCTAssertLessThan(r.activeKcal, 1100)
        XCTAssertEqual(Strain.strain(fromLoad: Strain.load(fromStrain: 13.3)), 13.3, accuracy: 1e-6)
    }

    func testLightLongActivityCaloriesAreModest() {
        // 6 h walking around at ~40 % HRR (HR 110 with resting 47 and max 204): about 3–4 kcal/min, not Keytel's ~9
        let p = PhysioProfile(sex: .male, age: 21, weightKg: 92, heightCm: 186, maxHROverride: 204)
        let s = (0..<(6 * 3600)).map { StrapSample(ts: $0, bpm: 110, rr: []) }
        let r = Strain.compute(s, profile: p, restingHR: 47)
        let perMin = r.kcal / 360
        XCTAssertGreaterThan(perMin, 2.5)
        XCTAssertLessThan(perMin, 5.5)
        // running at 85 % HRR keeps the full exercise equation
        let run = (0..<3600).map { StrapSample(ts: $0, bpm: UInt8(47 + 0.85 * 157), rr: []) }
        XCTAssertGreaterThan(Strain.compute(run, profile: p, restingHR: 47).kcal / 60, 13)
    }

    func testCalibratingRecoveryShowsAClearDrop() {
        // two good nights, then HRV −28 % and resting HR +4: the population estimate alone said 90
        let b = Baseline.from(hrv: [110, 116], rhr: [47, 44], resp: [9.8, 9.9], temp: [])
        let r = Recovery.compute(hrv: 79, rhr: 50, resp: 12.3, skinTemp: nil, sleepPerformance: 100, baseline: b)!
        XCTAssertTrue(r.calibrating)
        XCTAssertEqual(r.provisional, true)
        XCTAssertEqual(r.baselineDays, 2)
        XCTAssertLessThan(r.score, 70)
        XCTAssertGreaterThan(r.score, 20)
        // a normal night with the same short baseline stays high
        let ok = Recovery.compute(hrv: 113, rhr: 45, resp: 9.9, skinTemp: nil, sleepPerformance: 100, baseline: b)!
        XCTAssertGreaterThan(ok.score, 75)
        // two weeks of nights: no longer provisional
        let full = Baseline.from(hrv: Array(repeating: 100, count: 14), rhr: Array(repeating: 48, count: 14), resp: [], temp: [])
        XCTAssertEqual(Recovery.compute(hrv: 100, rhr: 48, resp: nil, skinTemp: nil, sleepPerformance: 90, baseline: full)!.provisional, false)
    }

    func testDayAnalyzerEndToEnd() {
        var gen = SyntheticGenerator(seed: 3)
        let p = PhysioProfile()
        var history: [DayMetrics] = []
        var last: DayReport?
        var totalActs = 0
        for d in 0..<8 {
            let ds = day0 + d * 86400
            let samples = makeDay(&gen, dayStart: ds, rhr: 52 + gen.normal(), rmssd: 70 + 6 * gen.normal(), workout: d % 2 == 0)
            let rep = DayAnalyzer.analyze(samples: samples, dayKey: "d\(d)", dayStart: ds, dayEnd: ds + 86400,
                                          profile: p, history: history, now: ds + 86400)
            history.insert(rep.metrics, at: 0)
            totalActs += rep.activities.count
            if d % 2 == 0 { XCTAssertGreaterThan(rep.metrics.strain ?? 0, 10, "workout day strain") }
            else { XCTAssertLessThan(rep.metrics.strain ?? 99, 8, "rest day strain") }
            last = rep
        }
        let r = last!
        XCTAssertNotNil(r.recovery)
        XCTAssertFalse(r.recovery!.calibrating)
        XCTAssertNotNil(r.metrics.strain)
        XCTAssertNotNil(r.sleepScore)
        XCTAssertGreaterThanOrEqual(totalActs, 4)
        XCTAssertFalse(r.hrTimeline.isEmpty)
        // JSON round trip
        let data = try! JSONEncoder().encode(r)
        let back = try! JSONDecoder().decode(DayReport.self, from: data)
        XCTAssertEqual(back.metrics, r.metrics)
        print("recovery", r.recovery!.score, "strain", r.metrics.strain!, "sleepScore", r.sleepScore!.score,
              "kcal", r.metrics.kcal ?? 0, "acts", r.activities.count, "stress", r.metrics.avgStress ?? -1,
              "target", r.strainTarget!)
    }

    /// Going to bed before midnight: the window ends at midnight, so tonight's sleep appears truncated.
    /// It must not be counted as a nap of today (it used to inflate naps and lower the sleep need).
    func testEveningSleepIsNotANap() {
        var gen = SyntheticGenerator(seed: 11)
        let ds = day0
        let last = SyntheticGenerator.DayPlan(bedtime: ds - 2 * 3600, wake: ds + 7 * 3600, restingHR: 52, rmssd: 70, workout: nil)
        let tonight = SyntheticGenerator.DayPlan(bedtime: ds + 22 * 3600 + 1800, wake: ds + 31 * 3600, restingHR: 52, rmssd: 70, workout: nil)
        let samples = gen.samples(from: ds - 6 * 3600, to: ds + 15 * 3600, plan: last)
            + gen.samples(from: ds + 15 * 3600, to: ds + 86400, plan: tonight)
        let rep = DayAnalyzer.analyze(samples: samples, dayKey: "d", dayStart: ds, dayEnd: ds + 86400,
                                      profile: PhysioProfile(), history: [], now: ds + 86400)
        XCTAssertNotNil(rep.sleep)
        XCTAssertTrue(rep.naps.isEmpty, "naps: \(rep.naps.map { ($0.start - ds) / 60 })")
        XCTAssertEqual(rep.metrics.napMin ?? 0, 0)
        XCTAssertNotNil(rep.metrics.efficiency)
        XCTAssertNotNil(rep.metrics.wakeups)
    }

    /// An evening nap (20:00–21:00) counts, as long as it finished before the window edge.
    func testEveningNapCounts() {
        var gen = SyntheticGenerator(seed: 12)
        let ds = day0
        let night = SyntheticGenerator.DayPlan(bedtime: ds - 2 * 3600, wake: ds + 7 * 3600, restingHR: 52, rmssd: 70, workout: nil)
        let nap = SyntheticGenerator.DayPlan(bedtime: ds + 20 * 3600, wake: ds + 21 * 3600, restingHR: 52, rmssd: 70, workout: nil)
        let samples = gen.samples(from: ds - 6 * 3600, to: ds + 15 * 3600, plan: night)
            + gen.samples(from: ds + 15 * 3600, to: ds + 23 * 3600, plan: nap)
        let rep = DayAnalyzer.analyze(samples: samples, dayKey: "d", dayStart: ds, dayEnd: ds + 86400,
                                      profile: PhysioProfile(), history: [], now: ds + 23 * 3600)
        XCTAssertEqual(rep.naps.count, 1, "naps: \(rep.naps.map { ($0.start - ds) / 60 })")
        XCTAssertGreaterThan(rep.metrics.napMin ?? 0, 30)
    }

    func testWorkoutMinutesAreNeverStress() {
        var gen = SyntheticGenerator(seed: 5)
        let ds = day0
        let samples = makeDay(&gen, dayStart: ds, rhr: 52, rmssd: 70, workout: false)
        let all = DayAnalyzer.analyze(samples: samples, dayKey: "d", dayStart: ds, dayEnd: ds + 86400, profile: PhysioProfile(), history: [], now: ds + 86400)
        let rep = DayAnalyzer.analyze(samples: samples, dayKey: "d", dayStart: ds, dayEnd: ds + 86400, profile: PhysioProfile(), history: [],
                                      now: ds + 86400, workouts: [[ds + 8 * 3600, ds + 22 * 3600]])
        let inside = rep.stress.filter { $0.ts >= ds + 8 * 3600 && $0.ts < ds + 22 * 3600 }
        XCTAssertFalse(inside.isEmpty)
        XCTAssertTrue(inside.allSatisfy(\.active))
        XCTAssertLessThanOrEqual(rep.metrics.highStressMin ?? 0, all.metrics.highStressMin ?? 0)
    }

    func testDismissedNapIsDropped() {
        var gen = SyntheticGenerator(seed: 12)
        let ds = day0
        let night = SyntheticGenerator.DayPlan(bedtime: ds - 2 * 3600, wake: ds + 7 * 3600, restingHR: 52, rmssd: 70, workout: nil)
        let nap = SyntheticGenerator.DayPlan(bedtime: ds + 20 * 3600, wake: ds + 21 * 3600, restingHR: 52, rmssd: 70, workout: nil)
        let samples = gen.samples(from: ds - 6 * 3600, to: ds + 15 * 3600, plan: night)
            + gen.samples(from: ds + 15 * 3600, to: ds + 23 * 3600, plan: nap)
        let found = DayAnalyzer.analyze(samples: samples, dayKey: "d", dayStart: ds, dayEnd: ds + 86400,
                                        profile: PhysioProfile(), history: [], now: ds + 23 * 3600)
        XCTAssertEqual(found.naps.count, 1)
        let n = found.naps[0]
        let rep = DayAnalyzer.analyze(samples: samples, dayKey: "d", dayStart: ds, dayEnd: ds + 86400,
                                      profile: PhysioProfile(), history: [], now: ds + 23 * 3600,
                                      ignoredNaps: [[n.start + 120, n.end - 60]])
        XCTAssertTrue(rep.naps.isEmpty)
        XCTAssertEqual(rep.metrics.napMin ?? 0, 0)
        XCTAssertNotNil(rep.sleep, "the night is never dropped")
        XCTAssertEqual(rep.sleep?.start, found.sleep?.start)
    }

    /// Builds minute epochs from blocks of (minutes, hr, motion).
    func epochs(from t0: Int, _ blocks: [(Int, Double, Double)]) -> [MinuteEpoch] {
        var out: [MinuteEpoch] = []
        var t = t0
        var k = 0
        for (mins, hr, motion) in blocks {
            for _ in 0..<mins {
                k += 1
                let jitter = Double(k % 5) - 2
                let rrv = 60000 / (hr + jitter)
                out.append(MinuteEpoch(ts: t, hr: hr + jitter, hrMin: hr - 3, hrMax: hr + 3, rr: Array(repeating: rrv, count: Int(hr / 3)),
                                       motion: max(0, motion + jitter * 2), contact: 1, seconds: 60, skinTemp: 830,
                                       redMean: nil, redSD: nil, irMean: nil, irSD: nil))
                t += 60
            }
        }
        return out
    }

    /// A short waking in bed at dawn (HR a little up, some movement) does not split the night:
    /// real case 01:02–08:31 + «siesta» 09:23–10:14 → one sleep 01:02–10:14.
    func testStudyingAfterGettingUpIsNotSleep() {
        // real pattern of 2/12: asleep 01:10–08:10, then 4 h studying at a desk: heart rate as low as a
        // daytime nap (~62) but the wrist moves almost every minute (an occasional quiet minute)
        let t0 = day0 - 6 * 3600                      // 18:00
        var blocks: [(Int, Double, Double)] = [(430, 75, 450), (420, 49, 4)]     // 18:00–01:10 up · 01:10–08:10 asleep
        for _ in 0..<30 { blocks.append((7, 62, 180)); blocks.append((1, 60, 5)) } // 08:10–12:10 studying
        blocks.append((60, 85, 700))
        let s = SleepAnalyzer.detect(epochs(from: t0, blocks))
        let main = s.first { !$0.isNap }!
        XCTAssertEqual(Double(main.end - (t0 + 850 * 60)) / 60, 0, accuracy: 15, "ends near 08:10, not at noon")
        XCTAssertTrue(s.filter(\.isNap).isEmpty, "studying is no nap: \(s.map { ($0.start - t0) / 60 })")
    }

    func testLyingWithThePhoneBeforeSleepIsNotSleep() {
        let t0 = day0 - 6 * 3600
        let s = SleepAnalyzer.detect(epochs(from: t0, [(390, 78, 500), (40, 66, 300), (420, 49, 4), (120, 85, 700)]))
        let main = s.first { !$0.isNap }!
        XCTAssertEqual(Double(main.start - (t0 + 430 * 60)) / 60, 0, accuracy: 15, "starts when the phone goes down (01:10)")
    }

    func testWakingInBedDoesNotSplitTheNight() {
        let t0 = day0 - 6 * 3600                      // 18:00
        let ep = epochs(from: t0, [
            (420, 72, 500),     // 18:00–01:00 awake, moving
            (450, 45, 8),       // 01:00–08:30 asleep
            (50, 52, 110),      // 08:30–09:20 awake in bed: HR +7, some movement
            (55, 45, 6),        // 09:20–10:15 asleep again
            (120, 80, 600),     // up
        ])
        let s = SleepAnalyzer.detect(ep)
        XCTAssertEqual(s.filter { !$0.isNap }.count, 1)
        let main = s.first { !$0.isNap }!
        XCTAssertEqual(Double(main.end - (t0 + 960 * 60)) / 60, 15, accuracy: 15, "ends near 10:15")
        XCTAssertTrue(s.filter(\.isNap).isEmpty, "no separate nap: \(s.map { ($0.start - t0) / 60 })")
        XCTAssertGreaterThan(main.wasoMinutes, 20, "the waking counts as awake time inside the night")
    }

    /// An afternoon nap with an hour of real activity before the night stays separate.
    func testNapWithActivityStaysSeparate() {
        let t0 = day0 - 6 * 3600
        let ep = epochs(from: t0, [
            (60, 72, 500), (40, 48, 6),      // 18:00 awake, 19:00–19:40 nap
            (65, 85, 700),                    // 19:40–20:45 up and about
            (480, 45, 8),                     // 20:45–04:45 night
            (60, 80, 600),
        ])
        let s = SleepAnalyzer.detect(ep)
        XCTAssertEqual(s.count, 2, "\(s.map { (($0.start - t0) / 60, ($0.end - t0) / 60) })")
    }

    /// Real-night shape: heart rate drifts down all night (49 → 44 lpm). Deep sleep must still come
    /// early and REM late (before the fix: 0 min of deep in the first third, 79 min of REM).
    func testStagingFollowsNightStructureDespiteHRDrift() {
        let t0 = day0 - 6 * 3600
        var blocks: [(Int, Double, Double)] = [(420, 72, 500)]       // awake until 01:00
        let minutes = 540
        for i in stride(from: 0, to: minutes, by: 10) {
            let progress = Double(i) / Double(minutes)
            let trend = 50 - 6 * progress
            let inCycle = i % 90
            var hr = trend, motion = 10.0
            if progress < 0.45 && inCycle < 30 { hr = trend - 4; motion = 3 }          // deep early in each cycle
            else if progress > 0.25 && inCycle >= 60 { hr = trend + 4; motion = 5 }    // REM at the end of each cycle
            blocks.append((10, hr, motion))
        }
        blocks.append((60, 80, 600))
        let ep = epochs(from: t0, blocks)
        guard let s = SleepAnalyzer.detect(ep).first(where: { !$0.isNap }) else { return XCTFail("no sleep") }
        let half = s.stages.count / 2
        let first = Array(s.stages[..<half]), second = Array(s.stages[half...])
        let deep1 = first.filter { $0 == .deep }.count, deep2 = second.filter { $0 == .deep }.count
        let rem1 = first.filter { $0 == .rem }.count, rem2 = second.filter { $0 == .rem }.count
        XCTAssertGreaterThan(deep1, deep2 * 2, "deep early: \(deep1) vs \(deep2)")
        XCTAssertGreaterThan(rem2, rem1, "REM late: \(rem1) vs \(rem2)")
        XCTAssertTrue((2...7).contains(s.remCycles), "REM cycles \(s.remCycles)")
    }

    /// Daytime resting values come from still, awake minutes (the night stays the reference).
    func testDaytimeRestingValues() {
        let t0 = day0 + 10 * 3600
        let ep = epochs(from: t0, [(60, 75, 400), (40, 58, 5), (30, 90, 700), (30, 60, 8)])
        var m = DayMetrics(dayKey: "d", dayStart: day0)
        DayAnalyzer.fillDaytimeRest(&m, awake: ep)
        XCTAssertNotNil(m.dayRestHR)
        XCTAssertEqual(m.dayRestHR ?? 0, 57, accuracy: 3)
        XCTAssertGreaterThanOrEqual(m.dayStillMin ?? 0, 50)
        XCTAssertNotNil(m.daySkinTemp)
        // too little still time → no resting values
        var m2 = DayMetrics(dayKey: "d", dayStart: day0)
        DayAnalyzer.fillDaytimeRest(&m2, awake: epochs(from: t0, [(120, 80, 500), (10, 60, 5)]))
        XCTAssertNil(m2.dayRestHR)
    }

    func testTrainingLoad() {
        let s = TrainingLoad.summarize(dailyStrain: Array(repeating: 10, count: 21) + Array(repeating: 17, count: 7))
        XCTAssertNotNil(s.acwr)
        XCTAssertGreaterThan(s.acwr!, 1.2)
    }

    func testConsistency() {
        let beds = [0, 86400 + 600, 2 * 86400 - 600, 3 * 86400].map { $0 + 23 * 3600 }
        let c = SleepCoach.consistency(bedtimes: beds, wakeTimes: beds.map { $0 + 8 * 3600 })
        XCTAssertGreaterThan(c, 85)
    }
}
