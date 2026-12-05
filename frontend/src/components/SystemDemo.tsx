import { useEffect, useState } from 'react';
import {
  Activity,
  ChevronDown,
  CircleAlert,
  Gauge,
  List,
  LogIn,
  TriangleAlert,
} from 'lucide-react';
import {
  evidenceFiles,
  lifecycleEvidence,
  ruleControllerEvidence,
  telemetryEvidence,
} from '../data/projectEvidence';
import InteractivePipeline from './InteractivePipeline';

interface SystemDemoProps {
  onOpenWorkspace: () => void;
}

const signals = [
  { name: 'Ingress & Throughput', description: 'Số bản ghi tiếp nhận và xử lý mỗi giây.', icon: Activity },
  { name: 'p95 Latency', description: '95% bản ghi được đo hoàn thành trong thời gian bằng hoặc thấp hơn mức này.', icon: Gauge },
  { name: 'Error Rate', description: 'Tỷ lệ bản ghi lỗi hoặc không hợp lệ trong lần đo.', icon: CircleAlert },
  { name: 'Kafka Lag & CPU/RAM', description: 'Số bản ghi tồn đọng và mức sử dụng tài nguyên của host, VM hoặc container.', icon: TriangleAlert },
];

const sections = [
  { id: 'overview', label: 'Tổng quan' },
  { id: 'system-flow', label: 'Luồng kiến trúc' },
  { id: 'telemetry', label: 'Chỉ số vận hành' },
  { id: 'feedback-control', label: 'Agent cân bằng tải' },
  { id: 'experiments', label: 'Kết quả thực nghiệm' },
  { id: 'next-steps', label: 'Hướng phát triển' },
];

const lifecycleSteps = [
  {
    stage: 'Quan sát',
    title: `RAM khả dụng ${lifecycleEvidence.stop.hostRamAvailable}`,
    description: `${lifecycleEvidence.stop.model} đọc số liệu bộ nhớ máy chủ và chọn dừng mongo-express.`,
  },
  {
    stage: 'Thực thi',
    title: 'Dừng mongo-express',
    description: 'Safety Guard kiểm tra quyền, phụ thuộc và bộ nhớ. Actuator gọi Docker để dừng container.',
  },
  {
    stage: 'Khôi phục',
    title: 'Khởi động lại container',
    description: `Khi RAM khả dụng đạt ${lifecycleEvidence.start.hostRamAvailable}, ${lifecycleEvidence.start.model} chọn bật lại dịch vụ. Sau khi kiểm tra lại bộ nhớ, Actuator khởi động đúng container ID.`,
  },
  {
    stage: 'Kiểm tra sau khôi phục',
    title: `Kafka Lag = ${lifecycleEvidence.recovery.kafkaLag}`,
    description: `Pipeline tiếp tục xử lý ở tải thấp. ${lifecycleEvidence.recovery.windows} cửa sổ đo liên tiếp có thông lượng dương và p95 ${lifecycleEvidence.recovery.latencyP95}.`,
  },
];

function SectionNavigation() {
  const [initiallyOpen] = useState(() => window.matchMedia('(min-width: 1024px)').matches);
  const [currentSection, setCurrentSection] = useState(() => window.location.hash.slice(1) || 'overview');

  useEffect(() => {
    const updateSection = () => setCurrentSection(window.location.hash.slice(1) || 'overview');
    document.getElementById(window.location.hash.slice(1))?.scrollIntoView();
    window.addEventListener('hashchange', updateSection);
    return () => window.removeEventListener('hashchange', updateSection);
  }, []);

  return (
    <aside className="sticky top-0 z-20 border-b border-line/70 bg-surface lg:static lg:z-auto lg:border-b-0 lg:border-r">
      <details open={initiallyOpen} className="group px-4 py-3 lg:sticky lg:top-0 lg:px-3 lg:py-6">
        <summary className="flex cursor-pointer list-none items-center gap-2 rounded-lg px-3 py-2.5 text-sm font-semibold text-ink hover:bg-subtle focus-visible:outline focus-visible:outline-2 focus-visible:outline-accent [&::-webkit-details-marker]:hidden">
          <List className="h-4 w-4 text-accent" aria-hidden="true" />
          Mục lục
          <ChevronDown className="ml-auto h-4 w-4 text-muted transition-transform group-open:rotate-180" aria-hidden="true" />
        </summary>
        <nav aria-label="Điều hướng các mục" className="mt-2">
          <ul className="space-y-1">
            {sections.map(({ id, label }) => (
              <li key={id}>
                <a
                  href={`#${id}`}
                  aria-current={currentSection === id ? 'location' : undefined}
                  onClick={(event) => {
                    if (!window.matchMedia('(min-width: 1024px)').matches) {
                      event.currentTarget.closest('details')?.removeAttribute('open');
                    }
                  }}
                  className={`block rounded-r-lg border-l-2 px-3 py-2.5 text-sm font-medium focus-visible:outline focus-visible:outline-2 focus-visible:outline-accent ${currentSection === id
                    ? 'border-accent bg-accent/10 text-accent'
                    : 'border-transparent text-secondary hover:bg-subtle hover:text-ink'
                  }`}
                >
                  {label}
                </a>
              </li>
            ))}
          </ul>
        </nav>
      </details>
    </aside>
  );
}

export default function SystemDemo({ onOpenWorkspace }: SystemDemoProps) {
  return (
    <main className="bg-canvas text-ink lg:grid lg:grid-cols-[12rem_minmax(0,1fr)]">
      <SectionNavigation />
      <div className="min-w-0">
        <section id="overview" className="relative scroll-mt-20 lg:scroll-mt-4 overflow-hidden border-b border-line/70">
          <div className="absolute inset-0 overview-glow" />
          <div className="relative mx-auto max-w-7xl px-4 py-12 sm:px-6 lg:py-16">
            <h2 className="max-w-3xl text-4xl font-semibold leading-tight sm:text-5xl">
              Xử lý tin đăng và dự đoán giá bất động sản
            </h2>
            <p className="mt-5 max-w-3xl text-base leading-7 text-secondary sm:text-lg">
              Source Adapters đưa tin đăng vào Kafka theo schema chung. Processor kiểm tra và bổ sung dữ liệu trước khi lưu vào MongoDB. Model Trainer huấn luyện mô hình từ dữ liệu đủ điều kiện. FastAPI phục vụ dự đoán giá chào bán.
            </p>
            <div className="mt-8 flex flex-wrap gap-3">
              <a href="#system-flow" className="rounded bg-action px-5 py-3 text-sm font-semibold text-on-action hover:bg-action-hover">
                Xem luồng hệ thống
              </a>
              <button
                type="button"
                onClick={onOpenWorkspace}
                className="inline-flex items-center gap-2 rounded border border-line px-5 py-3 text-sm font-semibold hover:bg-subtle"
              >
                <LogIn className="h-4 w-4" /> Mở khu vực dự đoán
              </button>
            </div>
          </div>
        </section>

        <section id="system-flow" className="mx-auto max-w-[1500px] scroll-mt-20 lg:scroll-mt-4 px-4 py-12 sm:px-6">
          <SectionTitle title="Luồng kiến trúc hoạt động của hệ thống" />
          <InteractivePipeline />
        </section>

        <section id="telemetry" className="scroll-mt-20 lg:scroll-mt-4 border-y border-line/70 bg-subtle/45">
          <div className="mx-auto max-w-7xl px-4 py-12 sm:px-6">
            <SectionTitle title="Chỉ số vận hành" />
            <div className="mt-6 grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
              {signals.map(({ name, description, icon: Icon }) => (
                <article key={name} className="rounded-xl border border-line/70 bg-surface p-5">
                  <h3 className="flex items-center gap-2 text-base font-semibold"><Icon className="h-5 w-5 shrink-0 text-accent" aria-hidden="true" />{name}</h3>
                  <p className="mt-2 text-sm leading-6 text-muted">{description}</p>
                </article>
              ))}
            </div>
          </div>
        </section>

        <section id="feedback-control" className="mx-auto max-w-7xl scroll-mt-20 lg:scroll-mt-4 px-4 py-12 sm:px-6">
          <SectionTitle title="Agent điều phối cân bằng tải" />
          <p className="mt-3 max-w-3xl text-sm leading-6 text-secondary">
            LLM Feedback Control Agent dùng số liệu vận hành để đề xuất tốc độ tiếp nhận, quyền huấn luyện và thao tác trên dịch vụ phụ trợ. Safety Guard kiểm tra từng quyết định trước khi Actuator thực thi.
          </p>
          <h3 className="mt-7 text-lg font-semibold">Thực nghiệm dừng và khởi động lại mongo-express</h3>
          <p className="mt-1 text-sm text-muted">{lifecycleEvidence.date} · Tải thấp có kiểm soát</p>
          <ol className="mt-5 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
            {lifecycleSteps.map(({ stage, title, description }, index) => (
              <li key={stage} className="rounded-xl border border-line/70 bg-surface p-4">
                <p className="flex items-center gap-2 text-sm font-medium text-accent">
                  <span className="grid h-6 w-6 shrink-0 place-items-center rounded-full bg-accent/15 text-xs" aria-hidden="true">{index + 1}</span>
                  {stage}
                </p>
                <h4 className="mt-3 text-base font-semibold text-ink">{title}</h4>
                <p className="mt-2 text-sm leading-6 text-muted">{description}</p>
              </li>
            ))}
          </ol>
          <EvidenceSource path={lifecycleEvidence.source} />
        </section>

        <section id="experiments" className="scroll-mt-20 lg:scroll-mt-4 border-y border-line/70 bg-subtle/45">
          <div className="mx-auto max-w-7xl px-4 py-12 sm:px-6">
            <SectionTitle title="Kết quả thực nghiệm" />
            <div className="mt-6 grid gap-8 xl:grid-cols-2">
              <article>
                <h3 className="text-lg font-semibold">Thu thập telemetry trong phiên hai giờ</h3>
                <div className="mt-4 grid gap-3 sm:grid-cols-3">
                  {telemetryEvidence.map((item) => (
                    <div key={item.label} className="rounded-xl border border-line/70 bg-surface p-4">
                      <p className="text-2xl font-semibold text-accent">{item.value}</p>
                      <p className="mt-1 text-sm font-medium">{item.label}</p>
                      <p className="mt-2 text-xs leading-5 text-muted">{item.explanation}</p>
                    </div>
                  ))}
                </div>
                <EvidenceSource path={evidenceFiles.telemetry} />
              </article>
              <article>
                <h3 className="text-lg font-semibold">Đối chứng với Rule-Based Controller</h3>
                <p className="mt-1 text-sm text-muted">Cụm đầy đủ, ngày 21/09/2026. Lượt đối chứng chạy với bộ điều khiển tắt.</p>
                <dl className="mt-4 space-y-3">
                  {ruleControllerEvidence.map((row) => (
                    <div key={row.metric} className="flex items-center justify-between gap-4 rounded-lg border border-line/70 bg-surface px-4 py-3">
                      <dt className="text-sm text-secondary">{row.metric}</dt>
                      <dd className={`text-right text-sm font-semibold ${row.direction === 'lower' ? 'text-success' : 'text-secondary'}`}>{row.change}</dd>
                    </div>
                  ))}
                </dl>
                <EvidenceSource path={evidenceFiles.controller} />
              </article>
            </div>
          </div>
        </section>

        <section id="next-steps" className="mx-auto max-w-7xl scroll-mt-20 lg:scroll-mt-4 px-4 py-12 sm:px-6">
          <SectionTitle title="Hướng phát triển" />
          <p className="mt-3 max-w-3xl text-sm leading-6 text-secondary">
            Trên tập kiểm thử trích từ phiên tải hai giờ, mô hình dự báo trước 5 và 10 phút cho sai số thấp hơn phương pháp giữ nguyên giá trị gần nhất. Kết quả hiện ở giai đoạn đánh giá offline.
          </p>
          <ul className="mt-4 list-disc space-y-2 pl-5 text-sm leading-6 text-secondary">
            <li>Đánh giá khả năng duy trì tỷ lệ phục vụ khi LLM điều tiết ở tải cao.</li>
            <li>Thử tích hợp Load Forecast vào bộ điều khiển với Safety Guard.</li>
            <li>Đánh giá Extraction Agent trên dữ liệu có hai người gán nhãn độc lập.</li>
            <li>Đánh giá khả năng tổng quát hóa của mô hình giá trên tập dữ liệu độc lập.</li>
          </ul>
        </section>
      </div>
    </main>
  );
}

function SectionTitle({ title }: { title: string }) {
  return <h2 className="max-w-3xl text-2xl font-semibold sm:text-3xl">{title}</h2>;
}

function EvidenceSource({ path }: { path: string }) {
  return <p className="mt-4 break-all font-mono text-xs leading-5 text-muted">{path}</p>;
}
