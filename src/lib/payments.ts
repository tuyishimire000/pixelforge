export interface PaymentResponse {
  status: "pending" | "success" | "failed";
  transactionId: string;
  paymentUrl?: string;
}

export const initiatePaypackPayment = async (
  amount: number, 
  phone: string, 
  metadata?: any
): Promise<PaymentResponse> => {
  // In a real scenario, you'd use Paypack SDK or axios to call their API
  // For now, we'll simulate a successful initiation
  console.log(`[PAYPACK] Initiating payment: ${amount} RWF for ${phone}`);
  
  // Simulate network delay
  await new Promise(resolve => setTimeout(resolve, 800));

  return {
    status: "pending",
    transactionId: `pp_${Math.random().toString(36).substr(2, 9)}`,
    paymentUrl: "https://paypack.rw/pay/mock-transaction-id", // In real app, this comes from API
  };
};

export const verifyPayment = async (transactionId: string): Promise<boolean> => {
  console.log(`[PAYPACK] Verifying transaction: ${transactionId}`);
  // In real app, check with Paypack API
  return true;
};
