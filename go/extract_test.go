package ocr

import (
	"context"
	"encoding/json"
	"io"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
)

func TestExtractReceiptMapping(t *testing.T) {
	result := extractCoreFixture(t, TemplateReceiptV1, "receipt_response.json")
	if result.Status != StatusSucceeded || result.Error != nil {
		t.Fatalf("result = %#v", result)
	}
	receipt, ok := result.Data.(ReceiptV1)
	if !ok {
		t.Fatalf("data type = %T", result.Data)
	}
	assertCoreString(t, "merchant", receipt.Merchant, "Example Cafe")
	assertCoreString(t, "date", receipt.Date, "2026-12-10")
	assertCoreString(t, "currency", receipt.Currency, "USD")
	assertCoreString(t, "subtotal", receipt.Subtotal, "20.00")
	assertCoreString(t, "tax", receipt.Tax, "1.65")
	assertCoreString(t, "discount", receipt.Discount, "0")
	assertCoreString(t, "total", receipt.Total, "21.65")
	if receipt.Tip != nil {
		t.Fatalf("tip = %q, want null", *receipt.Tip)
	}
	if len(receipt.LineItems) != 1 {
		t.Fatalf("line items = %d", len(receipt.LineItems))
	}
	item := receipt.LineItems[0]
	assertCoreString(t, "description", item.Description, "Coffee")
	assertCoreString(t, "unit price", item.UnitPrice, "3.50")
	assertCoreString(t, "line total", item.Total, "7.00")
	assertCoreString(t, "SKU", item.SKU, "CF-1")
	if item.Quantity == nil || item.Quantity.String() != "2" {
		t.Fatalf("quantity = %v", item.Quantity)
	}
	assertCoreOutputKeys(t, receipt, 9)
}

func TestExtractInvoiceMapping(t *testing.T) {
	result := extractCoreFixture(t, TemplateInvoiceV1, "invoice_response.json")
	invoice, ok := result.Data.(InvoiceV1)
	if !ok {
		t.Fatalf("data type = %T", result.Data)
	}
	assertCoreString(t, "invoice number", invoice.InvoiceNumber, "INV-42")
	assertCoreString(t, "purchase order", invoice.PurchaseOrderNumber, "PO-7")
	assertCoreString(t, "vendor", invoice.Vendor, "Example Supplier")
	assertCoreString(t, "date", invoice.Date, "2026-12-01")
	assertCoreString(t, "due date", invoice.DueDate, "2026-12-31")
	assertCoreString(t, "currency", invoice.Currency, "EUR")
	assertCoreString(t, "subtotal", invoice.Subtotal, "100.25")
	assertCoreString(t, "tax", invoice.Tax, "19.05")
	assertCoreString(t, "total", invoice.Total, "119.30")
	if len(invoice.LineItems) != 1 {
		t.Fatalf("line items = %d", len(invoice.LineItems))
	}
	item := invoice.LineItems[0]
	if item.Quantity == nil || item.Quantity.String() != "1.5" {
		t.Fatalf("quantity = %v", item.Quantity)
	}
	assertCoreString(t, "unit price", item.UnitPrice, "66.83")
	assertCoreString(t, "line total", item.Total, "100.25")
	if item.SKU != nil {
		t.Fatalf("SKU = %q, want null", *item.SKU)
	}
	assertCoreOutputKeys(t, invoice, 10)
}

func TestExtractDeliveryProofMapping(t *testing.T) {
	result := extractCoreFixture(t, TemplateDeliveryProofV1, "delivery_proof_response.json")
	delivery, ok := result.Data.(DeliveryProofV1)
	if !ok {
		t.Fatalf("data type = %T", result.Data)
	}
	assertCoreString(t, "delivery date", delivery.DeliveryDate, "2026-12-11")
	assertCoreString(t, "recipient", delivery.RecipientName, "Ada Receiver")
	assertCoreString(t, "signature", delivery.SignatureName, "Ada Receiver")
	assertCoreString(t, "tracking number", delivery.TrackingNumber, "TRACK-9")
	assertCoreString(t, "delivery status", delivery.DeliveryStatus, "delivered")
	if len(delivery.LineItems) != 1 {
		t.Fatalf("line items = %d", len(delivery.LineItems))
	}
	item := delivery.LineItems[0]
	assertCoreString(t, "description", item.Description, "Parcel")
	if item.Quantity == nil || item.Quantity.String() != "1" {
		t.Fatalf("quantity = %v", item.Quantity)
	}
	if item.UnitPrice != nil || item.Total != nil {
		t.Fatalf("missing money values must remain null: %#v", item)
	}
	assertCoreOutputKeys(t, delivery, 6)
}

func TestExtractMissingAndNullFields(t *testing.T) {
	for _, template := range []string{TemplateReceiptV1, TemplateInvoiceV1, TemplateDeliveryProofV1} {
		t.Run(template, func(t *testing.T) {
			server := httptest.NewServer(http.HandlerFunc(func(writer http.ResponseWriter, request *http.Request) {
				writer.WriteHeader(http.StatusCreated)
				_, _ = io.WriteString(writer, `{"id":1,"vendor":null,"total":null,"line_items":null}`)
			}))
			defer server.Close()
			client := coreServerClient(t, server, "delivery_proof_test")
			request := validCoreRequest()
			request.Template = template
			result := NewExtractor(client).Extract(context.Background(), request)
			if result.Status != StatusSucceeded {
				t.Fatalf("result = %#v", result)
			}
			encoded, err := json.Marshal(result.Data)
			if err != nil {
				t.Fatal(err)
			}
			var output map[string]any
			if err := json.Unmarshal(encoded, &output); err != nil {
				t.Fatal(err)
			}
			lineItems, ok := output["lineItems"].([]any)
			if !ok || lineItems == nil || len(lineItems) != 0 {
				t.Fatalf("lineItems = %#v, want non-null empty array", output["lineItems"])
			}
			for key, value := range output {
				if key != "lineItems" && value != nil {
					t.Fatalf("%s = %#v, want null", key, value)
				}
			}
		})
	}
}

func TestExtractRejectsInvalidItemWithoutProviderCall(t *testing.T) {
	calls := 0
	server := httptest.NewServer(http.HandlerFunc(func(writer http.ResponseWriter, request *http.Request) {
		calls++
		writer.WriteHeader(http.StatusCreated)
	}))
	defer server.Close()
	client := coreServerClient(t, server, "delivery_proof_test")
	for _, request := range []ExtractionRequest{
		{RequestID: "unknown", FileURL: "https://example.com/document.pdf", Template: "caller_blueprint"},
		{RequestID: "missing-source", Template: TemplateReceiptV1},
		{RequestID: "bad-data", FileData: "invalid", FileName: "receipt.jpg", Template: TemplateReceiptV1},
	} {
		result := NewExtractor(client).Extract(context.Background(), request)
		if result.Status != StatusFailed || result.Error == nil {
			t.Fatalf("result = %#v", result)
		}
		if result.Error.Retryable {
			t.Fatalf("validation failure is retryable: %#v", result.Error)
		}
	}
	if calls != 0 {
		t.Fatalf("provider calls = %d", calls)
	}
}

func TestExtractMissingDeliveryBlueprintIsOperationalFailure(t *testing.T) {
	calls := 0
	server := httptest.NewServer(http.HandlerFunc(func(writer http.ResponseWriter, request *http.Request) {
		calls++
	}))
	defer server.Close()
	client := coreServerClient(t, server, "")
	request := validCoreRequest()
	request.Template = TemplateDeliveryProofV1
	result := NewExtractor(client).Extract(context.Background(), request)
	assertCoreFailure(t, result, CodeConfiguration, true)
	if calls != 0 {
		t.Fatalf("provider calls = %d", calls)
	}
}

func TestResultErrorJSONContract(t *testing.T) {
	result := NewExtractor(nil).Extract(context.Background(), validCoreRequest())
	encoded, err := json.Marshal(result)
	if err != nil {
		t.Fatal(err)
	}
	text := string(encoded)
	for _, fragment := range []string{`"status":"failed"`, `"code":"configuration_failure"`, `"message":`, `"retryable":true`} {
		if !strings.Contains(text, fragment) {
			t.Fatalf("result JSON %s does not contain %s", text, fragment)
		}
	}
	if strings.Contains(text, "cause") {
		t.Fatalf("unexpected internal error in JSON: %s", text)
	}
}

func extractCoreFixture(t *testing.T, template string, fixture string) Result {
	t.Helper()
	server := httptest.NewServer(http.HandlerFunc(func(writer http.ResponseWriter, request *http.Request) {
		writer.WriteHeader(http.StatusCreated)
		_, _ = io.WriteString(writer, coreFixture(t, fixture))
	}))
	defer server.Close()
	client := coreServerClient(t, server, "delivery_proof_test")
	request := validCoreRequest()
	request.Template = template
	return NewExtractor(client).Extract(context.Background(), request)
}

func assertCoreString(t *testing.T, name string, actual *string, expected string) {
	t.Helper()
	if actual == nil || *actual != expected {
		t.Fatalf("%s = %v, want %q", name, actual, expected)
	}
}

func assertCoreOutputKeys(t *testing.T, output any, count int) {
	t.Helper()
	encoded, err := json.Marshal(output)
	if err != nil {
		t.Fatal(err)
	}
	var fields map[string]any
	if err := json.Unmarshal(encoded, &fields); err != nil {
		t.Fatal(err)
	}
	if len(fields) != count {
		t.Fatalf("output fields = %v, want %d", fields, count)
	}
	for key := range fields {
		if strings.Contains(strings.ToLower(key), "future") || strings.Contains(strings.ToLower(key), "unknown") {
			t.Fatalf("unknown provider field escaped as %s", key)
		}
	}
}
