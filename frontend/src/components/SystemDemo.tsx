import {
  Activity,
  ArrowDown,
  ArrowRight,
  Bot,
  CheckCircle2,
  CircleAlert,
  CloudCog,
  Gauge,
  LogIn,
  PauseCircle,
  RotateCcw,
  ShieldCheck,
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
  { name: 'Lưu lượng', value: 'bản ghi/giây', description: 'Nhu cầu gửi vào và lượng hệ thống thực sự nhận.', icon: Activity },
  { name: 'Độ trễ đuôi', value: 'p95', description: '95% tác vụ hoàn thành không chậm hơn giá trị này.', icon: Gauge },
  { name: 'Lỗi', value: 'tỷ lệ lỗi', description: 'Bao nhiêu tác vụ thất bại, retry hoặc bị từ chối.', icon: CircleAlert },
  { name: 'Bão hòa', value: 'độ tồn đọng + CPU/RAM', description: 'Hàng đợi và tài nguyên cho biết hệ thống đang “đầy” tới đâu.', icon: TriangleAlert },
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
              HomeNest là nền tảng xử lý dữ liệu bất động sản được tự triển khai bằng Docker Compose. Dữ liệu từ các bộ đọc nguồn được đưa về một cấu trúc chung và gửi theo URL vào cụm Kafka ba broker. Ba Processor trong cùng nhóm lần lượt lưu bản gốc, chuẩn hóa giá/diện tích, bổ sung thông tin địa lý, kiểm tra hợp lệ, trùng lặp và bất thường giá trước khi ghi mới hoặc cập nhật MongoDB. Nếu tin đăng thiếu trường nhưng còn văn bản nguồn, hệ thống gửi yêu cầu bất đồng bộ tới Agent trích xuất, kiểm tra cấu trúc và bằng chứng rồi đưa kết quả về Processor xác thực lần cuối.
            </p>
            <p className="mt-3 max-w-3xl text-sm leading-6 text-slate-400 sm:text-base">
              Dữ liệu hợp lệ, không mang cờ kiểm thử được dịch vụ huấn luyện riêng sử dụng để tạo mô hình dự đoán giá; FastAPI có xác thực phục vụ dự đoán cho giao diện React. Prometheus và Grafana thu, hiển thị chỉ số từ bộ lấy dữ liệu nguồn, ba Processor, dịch vụ huấn luyện, Agent trích xuất và Stress Agent. Riêng số liệu điều tiết được đọc trực tiếp từ vị trí đọc/ghi Kafka, chỉ số Processor và tài nguyên Docker/VM/máy chủ để tính lưu lượng, p95, lỗi, độ tồn đọng cùng CPU/RAM theo đúng phạm vi. Agent dùng số liệu này để đề xuất tốc độ nhận, quyền huấn luyện, tài nguyên và vòng đời dịch vụ phụ; bộ kiểm tra an toàn xác minh giới hạn, quan hệ phụ thuộc, thời gian chờ, RAM và trạng thái xử lý hàng đợi trước khi thi hành.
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
              <StatusRow label="Thu thập số liệu liên tục" status="Đã vận hành 2 giờ" tone="success" />
              <StatusRow label="Điều phối vòng đời container" status="Đã xác nhận dừng · bật" tone="success" />
              <StatusRow label="Vòng điều tiết của Agent" status="Đã vận hành qua bộ kiểm tra an toàn" tone="success" />
              <StatusRow label="Dự báo tải" status="Đã đánh giá ngoại tuyến · chuẩn bị tích hợp điều khiển" tone="neutral" />
            </div>
          </div>
        </div>
      </section>

      <section id="system-flow" className="mx-auto max-w-[1500px] px-4 py-16">
        <SectionTitle eyebrow="Từ đầu vào đến kết quả" title="Dữ liệu đi qua hệ thống như thế nào?" />
        <InteractivePipeline />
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
          <p className="mt-5 text-sm text-slate-400">Các chỉ số CPU/RAM được gắn phạm vi đo — máy chủ, VM hoặc container — để bộ điều khiển diễn giải và hành động chính xác.</p>
        </div>
      </section>

      <section className="mx-auto max-w-7xl px-4 py-16">
        <SectionTitle eyebrow="Một chu trình đã được kiểm chứng" title="Agent đã quan sát và hành động ra sao?" />
        <p className="mt-4 max-w-3xl text-sm leading-6 text-slate-400">
          Thực nghiệm chức năng sử dụng tải kiểm thử có kiểm soát. Agent đưa ra hai quyết định vòng đời riêng biệt; bộ kiểm tra an toàn xác thực quyền, quan hệ phụ thuộc và điều kiện RAM trước khi thi hành.
        </p>
        <div className="mt-10 grid gap-4 lg:grid-cols-[1fr_auto_1fr_auto_1fr] lg:items-stretch">
          <TimelineCard icon={Bot} step="Quan sát" title="RAM khả dụng 9,73%" body="Gemini 3.6 Flash chọn dừng mongo-express, một dịch vụ không thiết yếu cho luồng xử lý." />
          <ArrowDown className="mx-auto h-5 w-5 text-slate-600 lg:hidden" />
          <ArrowRight className="m-auto hidden h-5 w-5 text-slate-600 lg:block" />
          <TimelineCard icon={PauseCircle} step="Bảo vệ" title="Chờ điều kiện an toàn" body="Tạm ngưng phát tải mới và xác thực thời hạn quyết định, quan hệ phụ thuộc cùng ngưỡng RAM trước khi thi hành." />
          <ArrowDown className="mx-auto h-5 w-5 text-slate-600 lg:hidden" />
          <ArrowRight className="m-auto hidden h-5 w-5 text-slate-600 lg:block" />
          <TimelineCard icon={RotateCcw} step="Khôi phục" title="RAM khả dụng 11,67%" body="Mô hình Gemini dự phòng chọn bật lại đúng container; hệ thống tiếp tục ở 0,2 bản ghi/giây và kết thúc với độ tồn đọng bằng 0." />
        </div>
        <div className="mt-6 rounded-xl border border-cyan-400/20 bg-cyan-400/5 p-5 text-sm leading-6 text-cyan-100">
          <strong>Phạm vi thực nghiệm:</strong> lượt chạy xác nhận chu trình quan sát → quyết định → kiểm tra an toàn → thực thi → khôi phục. Phép thử đối chứng A/B khi quá tải sử dụng cùng kịch bản tải, seed và tài nguyên.
        </div>
        <EvidenceSource path={lifecycleEvidence.source} />
      </section>

      <section className="border-y border-white/10 bg-white/[0.025]">
        <div className="mx-auto grid max-w-7xl gap-10 px-4 py-16 lg:grid-cols-2">
          <div>
            <SectionTitle eyebrow="Quan sát liên tục" title="Hệ thống đã thu được những số liệu nào?" />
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
              Kết quả A/B này đo bộ điều khiển theo luật. Cơ chế giới hạn tiếp nhận ưu tiên hạ độ tồn đọng và p95 bằng cách kiểm soát lượng nhận, vì vậy thông lượng và phần tải vượt ngưỡng được trình bày đồng thời.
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
              <li>• Luồng Kafka → Processor → MongoDB hoạt động và có số liệu giám sát.</li>
              <li>• Bộ điều khiển theo luật có thể giảm tải và xử lý hết hàng đợi.</li>
              <li>• Agent đã dừng/bật lại container trong một thử nghiệm có bộ kiểm tra an toàn.</li>
              <li>• Dự báo 5 và 10 phút vượt mốc giữ nguyên giá trị gần nhất trên một phiên tải kiểm thử hai giờ.</li>
            </ul>
          </div>
          <div className="rounded-xl border border-cyan-400/20 bg-cyan-400/5 p-6">
            <h3 className="flex items-center gap-2 font-semibold text-cyan-200"><CloudCog className="h-5 w-5" /> Lộ trình nâng cấp</h3>
            <ul className="mt-4 space-y-3 text-sm leading-6 text-slate-300">
              <li>• Đánh giá đối chứng A/B khi quá tải cho Agent với cùng kịch bản tải, seed và tài nguyên.</li>
              <li>• Kết nối dự báo 5–10 phút vào bộ điều khiển theo từng giai đoạn có kiểm tra an toàn.</li>
              <li>• Mở rộng bộ đánh giá trích xuất thành tập dữ liệu có hai người gán nhãn và bước phân xử.</li>
              <li>• Đánh giá mô hình giá trên bộ dữ liệu độc lập để đo khả năng tổng quát hóa.</li>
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
