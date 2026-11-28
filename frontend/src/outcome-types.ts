import type { Application } from './types'
import type { RetakeApplication } from './retake-types'

export interface Arrangement { id: number; startsAt: string; endsAt: string; room: string; version: number; operatorName: string; updatedAt: string }
export interface ArrangementRevision { version: number; startsAt: string; endsAt: string; room: string; reason: string; operatorName: string; createdAt: string }
export interface ExamDetail { application: Application; teacherName: string; originalExamAt: string; arrangement: Arrangement | null; revisions: ArrangementRevision[] }
export interface GradeRevision { version: number; oldScore: number | null; score: number; reason: string; operatorName: string; createdAt: string }
export interface GradeArchive { id: number; gradeVersion: number; score: number; originalScore: number; studentName: string; studentNumber: string; courseCode: string; courseName: string; term: string; className: string; teacherName: string; comment: string; archiverName: string; archivedAt: string }
export interface ResultDetail { application: RetakeApplication; teacherName: string; score: number | null; version: number; updatedAt: string | null; operatorName: string | null; revisions: GradeRevision[]; archive: GradeArchive | null }
export const examTime = (value: string) => new Intl.DateTimeFormat('zh-CN', { timeZone: 'Asia/Shanghai', year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', hour12: false }).format(new Date(value))
export const beijingInput = (value: string) => new Date(new Date(value).getTime() + 8 * 3600000).toISOString().slice(0, 16)
