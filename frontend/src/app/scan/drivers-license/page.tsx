import { UploadFlow } from "@/components/upload/UploadFlow";
import { DOCUMENT_SPECS } from "@/lib/document-specs";

export const metadata = { title: "Read a Driver's License · Document Reader" };

export default function DriversLicensePage() {
  const spec = DOCUMENT_SPECS.drivers_license;
  return (
    <div className="space-y-6">
      <div>
        <p className="eyebrow mb-2">Driver&rsquo;s License</p>
        <h1 className="text-2xl text-fg-1">Read a driver&rsquo;s license</h1>
      </div>
      <UploadFlow spec={spec} />
    </div>
  );
}
