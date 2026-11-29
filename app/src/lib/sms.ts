// SMS STUB. Real texting needs a paid provider (e.g. Twilio) and phone-number
// verification, so for the challenge we only log what WOULD be sent.
// To make it real: replace the body of sendSms with a call to your provider.
export async function sendSms(to: string, body: string): Promise<{ stub: true }> {
  console.log(`[SMS STUB] to=${to}\n${body}\n`);
  return { stub: true };
}
