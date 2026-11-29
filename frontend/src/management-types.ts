export interface Rules { deferralAdvanceHours: number; retakeOpensAt: string | null; retakeClosesAt: string | null; reviewTimeoutHours: number; arrangementTimeoutHours: number; selectionTimeoutHours: number; gradeTimeoutDays: number; archiveTimeoutHours: number; reminderRepeatHours: number; remindersEnabled: boolean; assistanceEnabled: boolean }
export type NumericRule = Exclude<keyof Rules, 'retakeOpensAt' | 'retakeClosesAt' | 'remindersEnabled' | 'assistanceEnabled'>
export interface RuleView { version: number; rules: Rules; updatedAt: string; operatorName: string }
export interface RuleRevision { version: number; rules: Rules; reason: string; operatorName: string; createdAt: string }
export interface Citation { id: string; title: string; section: string; source: string; version: string }
export interface AssistantAnswer { outcome: 'ANSWERED' | 'NO_MATCH' | 'DISABLED' | 'UNAVAILABLE'; answer: string; citations: Citation[]; mode: string; knowledgeVersion: string; ruleVersion: number | null; notice: string }
export interface PendingReminder { source: 'DEFERRAL' | 'RETAKE'; applicationId: number; stage: string; stageLabel: string; stageStartedAt: string; ageHours: number; thresholdHours: number; recipientId: number; studentName: string; courseName: string }
export interface ReminderPage { items: PendingReminder[]; total: number; page: number; size: number; ruleVersion: number; enabled: boolean; basis: string }
export interface ReminderEvent { id: number; source: 'DEFERRAL' | 'RETAKE'; applicationId: number; stage: string; recipientName: string; ageHours: number; thresholdHours: number; ruleVersion: number; createdAt: string }
export interface ReminderRun { id: number; trigger: string; ruleVersion: number; examined: number; sent: number; suppressed: number; enabled: boolean; createdAt: string }
export interface WorkerState { running: boolean; intervalSeconds: number | null; lastAttempt: string | null; lastSuccess: string | null; lastError: string | null }
export interface AssistanceLog { id: number; actorId: number; topic: string; outcome: string; knowledgeVersion: string; ruleVersion: number | null; createdAt: string }
export interface Metrics { deferrals: number; deferralsApproved: number; retakes: number; pendingReview: number; rejected: number; retakesEnrolled: number; archived: number; passed: number; passRate: number | null; averageScore: number | null }
export interface StatisticsReport { scope: string; dimension: string; filters: { departmentId: number | null; courseId: number | null; term: string | null; createdFrom: string | null; createdTo: string | null }; generatedAt: string; total: Metrics; groups: (Metrics & { key: string; label: string })[]; scoreBands: { label: string; count: number }[]; basis: string[]; summary: string }
export interface StatisticsMeta { departments: { id: number; name: string }[]; courses: { id: number; name: string; code: string }[]; terms: string[] }
