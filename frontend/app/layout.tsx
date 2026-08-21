import "./globals.css";

export const metadata = {
  title: "GeneRisk — AI-Powered Genomic Risk Intelligence",
  description: "Upload your VCF, get an explainable, lifestyle-aware disease risk report.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body className="min-h-screen text-gray-800">{children}</body>
    </html>
  );
}
