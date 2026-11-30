import {
  Activity,
  ArrowDown,
  ArrowRight,
  Bot,
  CheckCircle2,
  CircleAlert,
  CloudCog,
  Database,
  Gauge,
  LogIn,
  PauseCircle,
  Radio,
  RotateCcw,
  ServerCog,
  ShieldCheck,
  TriangleAlert,
} from 'lucide-react';
import {
  evidenceFiles,
  lifecycleEvidence,
  ruleControllerEvidence,
  telemetryEvidence,
} from '../data/projectEvidence';

interface SystemDemoProps {
  onOpenWorkspace: () => void;
}

const flow = [
  { title: 'Nguồn & tiếp nhận', description: 'Adapter Alonhadat/Homedy đưa tin đăng về canonical schema v2; producer dùng URL làm Kafka key.', icon: Radio },
  { title: 'Cụm Kafka 3 broker', description: 'Các topic raw, stress và extraction có ba partition, replication factor 3 để đệm tải và giữ thứ tự theo URL.', icon: CloudCog },
  { title: 'Xử lý & trích xuất', description: 'Ba processor cùng consumer group lưu raw, chuẩn hóa, bổ sung thuộc tính, kiểm tra hợp lệ và trùng lặp; trường thiếu được chuyển bất đồng bộ qua extraction agent.', icon: ServerCog },
  { title: 'Lưu trữ, mô hình & API', description: 'MongoDB tách dữ liệu vận hành và tải thử; trainer riêng tạo model, FastAPI phục vụ dự đoán cho giao diện React.', icon: Database },
  { title: 'Giám sát & điều tiết', description: 'Prometheus/Grafana cấp telemetry; Agent đề xuất rate, quyền train và hành động container qua safety guard.', icon: ShieldCheck },
];

const signals = [
  { name: 'Lưu lượng', value: 'bản ghi/giây', description: 'Nhu cầu gửi vào và lượng hệ thống thực sự nhận.', icon: Activity },
  { name: 'Độ trễ đuôi', value: 'p95', description: '95% tác vụ hoàn thành không chậm hơn giá trị này.', icon: Gauge },
  { name: 'Lỗi', value: 'tỷ lệ lỗi', description: 'Bao nhiêu tác vụ thất bại, retry hoặc bị từ chối.', icon: CircleAlert },
  { name: 'Bão hòa', value: 'lag + CPU/RAM', description: 'Hàng đợi và tài nguyên cho biết hệ thống đang “đầy” tới đâu.', icon: TriangleAlert },
];

export default function SystemDemo({ onOpenWorkspace }: SystemDemoProps) {
  return (
    <main className="bg-slate-950 text-slate-100">
      <section className="relative overflow-hidden border-b border-white/10">
        <div className="absolute inset-0 bg-[radial-gradient(circle_at_top_right,_rgba(8,145,178,0.22),_transparent_45%)]" />
        <div className="relative mx-auto grid max-w-7xl gap-10 px-4 py-16 lg:grid-cols-[1.15fr_0.85fr] lg:items-center lg:py-24">
          <div>
            <p className="mb-4 inline-flex rounded-full border border-cyan-400/30 bg-cyan-400/10 px-3 py-1 text-xs font-semibold uppercase tracking-[0.18em] text-cyan-200">
              HomeNest · Demo vận hành
            </p>
            <h2 className="max-w-3xl text-4xl font-semibold leading-tight sm:text-5xl">
              Biến luồng tin đăng thành dữ liệu có thể xử lý, quan sát và điều tiết.
            </h2>
            <p className="mt-5 max-w-3xl text-base leading-7 text-slate-300 sm:text-lg">
              HomeNest là nền tảng xử lý dữ liệu bất động sản self-hosted trên Docker Compose. Dữ liệu từ các adapter nguồn được chuẩn hóa về schema chung và gửi theo URL vào cụm Kafka ba broker. Ba processor trong cùng consumer group thực hiện lưu bản raw, chuẩn hóa giá/diện tích, bổ sung thông tin địa lý, kiểm tra hợp lệ, trùng lặp và bất thường giá trước khi upsert MongoDB. Với tin đăng thiếu trường nhưng còn văn bản nguồn, pipeline chuyển bất đồng bộ qua extraction agent, kiểm tra schema và bằng chứng trích xuất rồi đưa về processor xác thực lần cuối.
            </p>
            <p className="mt-3 max-w-3xl text-sm leading-6 text-slate-400 sm:text-base">
              Dữ liệu hợp lệ và không mang dấu tải thử được trainer độc lập sử dụng để tạo model dự đoán giá; FastAPI có xác thực phục vụ dự đoán cho giao diện React. Prometheus/Grafana theo dõi lưu lượng, độ trễ p95/p99, lỗi, Kafka lag và CPU/RAM theo từng phạm vi. Từ telemetry này, Agent đề xuất tốc độ nhận, quyền huấn luyện, tài nguyên và vòng đời dịch vụ phụ; safety guard kiểm tra giới hạn, quan hệ phụ thuộc, thời gian chờ, RAM và trạng thái drain trước khi bộ thực thi hành động.
            </p>
            <div className="mt-8 flex flex-wrap gap-3">
              <a href="#system-flow" className="rounded bg-cyan-400 px-5 py-3 text-sm font-semibold text-slate-950 hover:bg-cyan-300">
                Xem luồng hệ thống
              </a>
              <button
                type="button"
                onClick={onOpenWorkspace}
                className="inline-flex items-center gap-2 rounded border border-white/20 px-5 py-3 text-sm font-semibold hover:bg-white/10"
              >
                <LogIn className="h-4 w-4" /> Mở khu vực dự đoán
              </button>
            </div>
          </div>
          <div className="rounded-2xl border border-white/10 bg-white/5 p-6 backdrop-blur">
            <div className="flex items-center justify-between">
              <span className="text-sm font-medium text-slate-300">Năng lực vận hành</span>
              <span className="inline-flex items-center gap-1 rounded-full bg-amber-400/10 px-3 py-1 text-xs font-semibold text-amber-200">
                <ShieldCheck className="h-3.5 w-3.5" /> Đã đối chiếu thực nghiệm
              </span>
            </div>
            <div className="mt-6 space-y-4">
              <StatusRow label="Telemetry liên tục" status="Đã vận hành 2 giờ" tone="success" />
              <StatusRow label="Điều phối vòng đời container" status="Đã xác nhận dừng · bật" tone="success" />
              <StatusRow label="Vòng điều khiển Agent" status="Đã vận hành với safety guard" tone="success" />
              <StatusRow label="Dự báo tải" status="Đã đánh giá offline · lộ trình predictive control" tone="neutral" />
            </div>
          </div>
        </div>
      </section>

      <section id="system-flow" className="mx-auto max-w-7xl px-4 py-16">
        <SectionTitle eyebrow="Từ đầu vào đến kết quả" title="Dữ liệu đi qua hệ thống như thế nào?" />
        <div className="mt-10 grid gap-4 md:grid-cols-2 xl:grid-cols-5">
          {flow.map(({ title, description, icon: Icon }, index) => (
            <div key={title} className="relative rounded-xl border border-white/10 bg-white/[0.04] p-5">
              <div className="flex items-start justify-between">
                <span className="grid h-10 w-10 place-items-center rounded-lg bg-cyan-400/10 text-cyan-300"><Icon className="h-5 w-5" /></span>
                <span className="text-xs font-semibold text-slate-500">0{index + 1}</span>
              </div>
              <h3 className="mt-5 font-semibold">{title}</h3>
              <p className="mt-2 text-sm leading-6 text-slate-400">{description}</p>
              {index < flow.length - 1 && <ArrowRight className="absolute -right-3 top-1/2 z-10 hidden h-5 w-5 text-cyan-500 xl:block" />}
            </div>
          ))}
        </div>
        <div className="mt-5 space-y-2 rounded-lg border border-cyan-400/20 bg-cyan-400/5 p-4 text-sm leading-6 text-slate-300">
          <p>Luồng chính ưu tiên xử lý xác định. Processor chỉ commit Kafka offset sau khi bản ghi đã được xử lý bền vững qua nhánh raw, hợp lệ, invalid hoặc DLQ và lưu checkpoint. Extraction chỉ được kích hoạt khi thiếu trường bắt buộc; kết quả quay lại processor để kiểm tra và merge, không ghi thẳng vào dữ liệu huấn luyện.</p>
          <p>Tải thử có seed được đưa vào topic và database riêng, mang cờ loại khỏi training. Training chạy ở service tách biệt với stream; controller tác động thông qua policy có thời hạn và các guard an toàn. Dự báo tải 5–10 phút đã được đánh giá offline làm cơ sở cho giai đoạn predictive control.</p>
        </div>
      </section>

      <section className="border-y border-white/10 bg-white/[0.025]">
        <div className="mx-auto max-w-7xl px-4 py-16">
          <SectionTitle eyebrow="Bốn tín hiệu vận hành" title="Hệ thống nhận biết tải tăng bằng gì?" />
          <div className="mt-10 grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            {signals.map(({ name, value, description, icon: Icon }) => (
              <article key={name} className="rounded-xl border border-white/10 bg-slate-950/60 p-5">
                <Icon className="h-5 w-5 text-cyan-300" />
                <p className="mt-4 text-xs font-semibold uppercase tracking-widest text-cyan-300">{value}</p>
                <h3 className="mt-1 text-lg font-semibold">{name}</h3>
                <p className="mt-2 text-sm leading-6 text-slate-400">{description}</p>
              </article>
            ))}
          </div>
          <p className="mt-5 text-sm text-slate-400">Các chỉ số CPU/RAM được gắn phạm vi đo — host, VM hoặc container — để controller diễn giải và hành động chính xác.</p>
        </div>
      </section>

      <section className="mx-auto max-w-7xl px-4 py-16">
        <SectionTitle eyebrow="Một vòng điều khiển đã chạy thật" title="Agent đã quan sát và hành động ra sao?" />
        <p className="mt-4 max-w-3xl text-sm leading-6 text-slate-400">
          Thực nghiệm chức năng sử dụng tải tổng hợp có kiểm soát. Agent đưa ra hai quyết định vòng đời; safety guard xác thực quyền, dependency và điều kiện RAM trước khi thi hành.
        </p>
        <div className="mt-10 grid gap-4 lg:grid-cols-[1fr_auto_1fr_auto_1fr] lg:items-stretch">
          <TimelineCard icon={Bot} step="Quan sát" title="RAM khả dụng 9,73%" body="Gemini 3.6 Flash chọn dừng mongo-express, một dịch vụ không thiết yếu cho pipeline." />
          <ArrowDown className="mx-auto h-5 w-5 text-slate-600 lg:hidden" />
          <ArrowRight className="m-auto hidden h-5 w-5 text-slate-600 lg:block" />
          <TimelineCard icon={PauseCircle} step="Bảo vệ" title="Guard chờ điều kiện an toàn" body="Tạm ngưng phát tải mới và xác thực lease, dependency cùng ngưỡng RAM trước khi thi hành quyết định." />
          <ArrowDown className="mx-auto h-5 w-5 text-slate-600 lg:hidden" />
          <ArrowRight className="m-auto hidden h-5 w-5 text-slate-600 lg:block" />
          <TimelineCard icon={RotateCcw} step="Khôi phục" title="RAM khả dụng 11,67%" body="Gemini fallback chọn bật lại đúng container; hệ thống tiếp tục ở 0,2 bản ghi/giây và kết thúc với lag 0." />
        </div>
        <div className="mt-6 rounded-xl border border-cyan-400/20 bg-cyan-400/5 p-5 text-sm leading-6 text-cyan-100">
          <strong>Phạm vi thực nghiệm:</strong> lượt chạy xác nhận chu trình quan sát → quyết định → kiểm tra an toàn → thực thi → khôi phục. Tác động định lượng của Agent được tách thành phép thử A/B overload với cùng workload, seed và tài nguyên.
        </div>
        <EvidenceSource path={lifecycleEvidence.source} />
      </section>

      <section className="border-y border-white/10 bg-white/[0.025]">
        <div className="mx-auto grid max-w-7xl gap-10 px-4 py-16 lg:grid-cols-2">
          <div>
            <SectionTitle eyebrow="Quan sát liên tục" title="Telemetry đã thu được gì?" />
            <div className="mt-8 grid gap-3 sm:grid-cols-3 lg:grid-cols-1 xl:grid-cols-3">
              {telemetryEvidence.map((item) => (
                <div key={item.label} className="rounded-xl border border-white/10 bg-slate-950/60 p-4">
                  <p className="text-2xl font-semibold text-cyan-200">{item.value}</p>
                  <p className="mt-1 text-sm font-medium">{item.label}</p>
                  <p className="mt-2 text-xs leading-5 text-slate-400">{item.explanation}</p>
                </div>
              ))}
            </div>
            <EvidenceSource path={evidenceFiles.telemetry} />
          </div>
          <div>
            <SectionTitle eyebrow="Kết quả đối chứng" title="Hiệu quả điều tiết và đánh đổi vận hành" />
            <div className="mt-8 space-y-3">
              {ruleControllerEvidence.map((row) => (
                <div key={row.metric} className="flex items-center justify-between gap-4 rounded-lg border border-white/10 bg-slate-950/60 px-4 py-3">
                  <span className="text-sm text-slate-300">{row.metric}</span>
                  <span className={row.direction === 'lower' ? 'font-semibold text-emerald-300' : 'font-semibold text-amber-200'}>{row.change}</span>
                </div>
              ))}
            </div>
            <p className="mt-4 text-sm leading-6 text-slate-400">
              Kết quả A/B này đo controller theo luật. Cơ chế admission control ưu tiên hạ lag và p95 bằng cách kiểm soát lượng nhận, vì vậy throughput và tải vượt ngưỡng được trình bày đồng thời.
            </p>
            <EvidenceSource path={evidenceFiles.controller} />
          </div>
        </div>
      </section>

      <section className="mx-auto max-w-7xl px-4 py-16">
        <SectionTitle eyebrow="Tổng kết năng lực" title="Năng lực đã xác nhận và lộ trình phát triển" />
        <div className="mt-10 grid gap-5 lg:grid-cols-2">
          <div className="rounded-xl border border-emerald-400/20 bg-emerald-400/5 p-6">
            <h3 className="flex items-center gap-2 font-semibold text-emerald-200"><CheckCircle2 className="h-5 w-5" /> Năng lực đã xác nhận</h3>
            <ul className="mt-4 space-y-3 text-sm leading-6 text-slate-300">
              <li>• Luồng Kafka → processor → MongoDB hoạt động và có telemetry.</li>
              <li>• Controller theo luật có thể giảm tải và drain hàng đợi.</li>
              <li>• Agent đã dừng/bật lại container trong một thử nghiệm chức năng có guard.</li>
              <li>• Dự báo 5 và 10 phút vượt persistence trên một phiên tải tổng hợp hai giờ.</li>
            </ul>
          </div>
          <div className="rounded-xl border border-cyan-400/20 bg-cyan-400/5 p-6">
            <h3 className="flex items-center gap-2 font-semibold text-cyan-200"><CloudCog className="h-5 w-5" /> Lộ trình nâng cấp</h3>
            <ul className="mt-4 space-y-3 text-sm leading-6 text-slate-300">
              <li>• Đánh giá A/B overload cho Agent với cùng workload, seed và tài nguyên.</li>
              <li>• Kết nối dự báo 5–10 phút vào predictive controller qua rollout có guard.</li>
              <li>• Mở rộng benchmark extraction thành dataset hai reviewer và adjudication.</li>
              <li>• Đánh giá mô hình giá trên snapshot độc lập để đo khả năng tổng quát hóa.</li>
            </ul>
          </div>
        </div>
      </section>
    </main>
  );
}

function SectionTitle({ eyebrow, title }: { eyebrow: string; title: string }) {
  return (
    <div>
      <p className="text-xs font-semibold uppercase tracking-[0.2em] text-cyan-300">{eyebrow}</p>
      <h2 className="mt-2 max-w-3xl text-3xl font-semibold">{title}</h2>
    </div>
  );
}

function TimelineCard({ icon: Icon, step, title, body }: { icon: typeof Bot; step: string; title: string; body: string }) {
  return (
    <article className="rounded-xl border border-white/10 bg-white/[0.04] p-5">
      <Icon className="h-5 w-5 text-cyan-300" />
      <p className="mt-4 text-xs font-semibold uppercase tracking-widest text-cyan-300">{step}</p>
      <h3 className="mt-1 font-semibold">{title}</h3>
      <p className="mt-2 text-sm leading-6 text-slate-400">{body}</p>
    </article>
  );
}

function StatusRow({ label, status, tone }: { label: string; status: string; tone: 'success' | 'warning' | 'neutral' }) {
  const toneClass = tone === 'success' ? 'text-emerald-300' : tone === 'warning' ? 'text-amber-200' : 'text-slate-400';
  return (
    <div className="flex items-center justify-between gap-4 border-b border-white/10 pb-3 text-sm last:border-0 last:pb-0">
      <span className="text-slate-300">{label}</span>
      <span className={`text-right font-semibold ${toneClass}`}>{status}</span>
    </div>
  );
}

function EvidenceSource({ path }: { path: string }) {
  return <p className="mt-4 break-all font-mono text-[11px] leading-5 text-slate-500">Nguồn: {path}</p>;
}
