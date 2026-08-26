import { UploadFlow } from "@/components/upload/UploadFlow";
import { DOCUMENT_SPECS } from "@/lib/document-specs";

export const metadata = { title: "Read a National ID · Document Reader" };

export default function NationalIdPage() {
  const spec = DOCUMENT_SPECS.national_id;
  return (
    <div className="space-y-6">
      <div>
        <p className="eyebrow mb-2">National ID</p>
        <h1 className="text-2xl text-fg-1">Read a national identity card</h1>
      </div>
      <UploadFlow spec={spec} />
    </div>
  );
}
