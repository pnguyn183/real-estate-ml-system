export interface EvidenceItem {
  label: string;
  value: string;
  explanation: string;
}

export const lifecycleEvidence = {
  date: '14/11/2026',
  source: 'docs/evidence/container-lifecycle-recovery-20261114.json',
  stop: {
    model: 'Gemini 3.6 Flash',
    hostRamAvailable: '9,73%',
  },
  start: {
    model: 'Gemini 3.5 Flash-Lite',
    hostRamAvailable: '11,67%',
  },
  recovery: { windows: 3, latencyP95: '48,75 ms', kafkaLag: 0 },
};

export const telemetryEvidence: EvidenceItem[] = [
  {
    label: 'Thời gian phát tải',
    value: '7.195 giây',
    explanation: 'Phiên tải tổng hợp với thời lượng mục tiêu 2 giờ.',
  },
  {
    label: 'Mẫu telemetry hợp lệ',
    value: '1.446',
    explanation: 'Các lần đo có đủ số liệu trong phiên.',
  },
  {
    label: 'Bản ghi được xác nhận',
    value: '219.434',
    explanation: 'Kafka xác nhận tiếp nhận. Kafka Lag cuối phiên bằng 0.',
  },
];

export const ruleControllerEvidence = [
  { metric: 'Đỉnh Kafka Lag', change: '-74,88%', direction: 'lower' },
  { metric: 'Độ trễ p95', change: '-65,74%', direction: 'lower' },
  { metric: 'Thông lượng commit', change: '214,17 → 184,96 bản ghi/s', direction: 'warning' },
  { metric: 'Bản ghi bị từ chối', change: '154 → 35.653', direction: 'warning' },
] as const;

export const evidenceFiles = {
  telemetry: 'docs/evidence/telemetry-session-20261114.json',
  controller: 'runtime/research/paired-v4-20260921/analysis/summary.json (artifact local)',
};
