import React, { useState, useEffect, useCallback } from 'react';
import LoadingMessage from '@/components/LoadingMessage';
import {
  Box,
  Container,
  Typography,
  Card,
  CardContent,
  Button,
  Tabs,
  Tab,
  Table,
  TableBody,
  TableCell,
  TableContainer,
  TableHead,
  TableRow,
  Paper,
  Chip,
  IconButton,
  TextField,
  InputAdornment,
  FormControl,
  InputLabel,
  Select,
  MenuItem,
  Dialog,
  DialogTitle,
  DialogContent,
  DialogActions,
  CircularProgress,
  Alert,
  Stepper,
  Step,
  StepLabel,
  Grid,
  Checkbox,
  Snackbar,
} from '@mui/material';
import {
  ArrowBack as ArrowBackIcon,
  TrendingUp as TrendingUpIcon,
  TrendingDown as TrendingDownIcon,
  AccountBalance as AccountBalanceIcon,
  Search as SearchIcon,
  Clear as ClearIcon,
  Upload as UploadIcon,
  Add as AddIcon,
  Delete as DeleteIcon,
  CheckCircle as CheckCircleIcon,
  Receipt as ReceiptIcon,
  FileDownload as FileDownloadIcon,
  Refresh as RefreshIcon,
  Close as CloseIcon,
  Link as LinkIcon,
  Sync as SyncIcon,
  CheckCircleOutline as CheckCircleOutlineIcon,
  LinkOff as LinkOffIcon,
} from '@mui/icons-material';
import {
  PieChart,
  Pie,
  Cell,
  BarChart,
  Bar,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip as RechartsTooltip,
  ResponsiveContainer,
  Legend,
  LineChart,
  Line,
  ReferenceLine,
} from 'recharts';
import { useNavigate } from 'react-router-dom';
import { apiRequest } from '@/lib/queryClient';
import { config } from '@/config/env';
import { supabase } from '@/lib/supabase';
import ProviderSelector from '@/components/ProviderSelector';
import { softSurfaceStrong } from '@/lib/surfaces';
import { useAssistantName } from '@/hooks/useAssistantName';

// ============== Types ==============

interface Category {
  id: string;
  name: string;
  type: 'income' | 'expense';
  color: string;
  is_default: boolean;
}

// ACC-1: where each transaction came from, and an honest sync message.
const SOURCE_LABEL: Record<string, string> = { xero: 'From Xero', xero_payment: 'From Xero (payment)', upload: 'Uploaded', manual: 'Typed in' };

function syncMessage(result: any, provider: string): { message: string; severity: 'success' | 'warning' | 'error' } {
  const t = result?.transactions ?? result;
  const inv = result?.invoices;
  if (t?.success === false) {
    const why = t?.error || (Array.isArray(t?.errors) && t.errors[0]) || 'Please try again.';
    return { message: `${provider} sync didn't finish: ${why}`, severity: 'error' };
  }
  const extra = [t?.duplicates_hidden ? `${t.duplicates_hidden} uploaded duplicate${t.duplicates_hidden === 1 ? '' : 's'} hidden` : '',
                 t?.needs_review ? `${t.needs_review} possible duplicate${t.needs_review === 1 ? '' : 's'} to check` : '']
    .filter(Boolean).join(', ');
  const counts = `${result?.new_transactions ?? t?.new ?? 0} new, ${result?.updated_transactions ?? t?.updated ?? 0} updated`;
  if (inv && inv.success === false) {
    return { message: `Transactions synced (${counts}), but invoices didn't: ${inv.error || 'please try again.'}`, severity: 'warning' };
  }
  if (t?.complete === false || inv?.complete === false) {
    const why = (Array.isArray(t?.errors) && t.errors[0]) || 'some invoices could not be saved';
    return { message: `${provider} sync: ${counts}, but not everything came through (${why}).${extra ? ' ' + extra + '.' : ''}`, severity: 'warning' };
  }
  const nothing = !(result?.new_transactions || result?.updated_transactions || t?.new || t?.updated);
  return { message: nothing && !extra ? `Everything is up to date with ${provider}.` : `${provider} sync complete: ${counts}.${extra ? ' ' + extra + '.' : ''}`,
           severity: 'success' };
}

interface Transaction {
  id: string;
  transaction_date: string;
  description: string;
  amount: number;
  type: 'income' | 'expense';
  reference?: string;
  payee_payer?: string;
  account?: string;
  notes?: string;
  is_reconciled: boolean;
  source?: 'xero' | 'xero_payment' | 'upload' | 'manual' | string;   // ACC-1: where it came from
  category?: {
    id: string;
    name: string;
    color: string;
  };
}

interface Summary {
  period: {
    start_date: string;
    end_date: string;
    label: string;
  };
  totals: {
    income: number;
    expense: number;
    net: number;
    transaction_count: number;
  };
  categories: {
    income: { name: string; color: string; total: number; count: number }[];
    expense: { name: string; color: string; total: number; count: number }[];
  };
  trend: { month: string; income: number; expense: number }[];
}

interface ColumnMapping {
  date_column?: string;
  description_column?: string;
  amount_column?: string;
  type_column?: string;
  income_column?: string;
  expense_column?: string;
  reference_column?: string;
  payee_column?: string;
}

// ============== Main Component ==============

interface AccountingProps {
  embedded?: boolean;
}

const ACCT_CACHE_KEY = 'bh_accounting_cache';
function getAccountingCache() {
  try {
    const raw = sessionStorage.getItem(ACCT_CACHE_KEY);
    return raw ? JSON.parse(raw) : null;
  } catch { return null; }
}

const Accounting: React.FC<AccountingProps> = ({ embedded = false }) => {
  const assistantName = useAssistantName();
  const navigate = useNavigate();
  const [activeTab, setActiveTab] = useState(0);
  const _cached = getAccountingCache();
  const [loading, setLoading] = useState(!_cached);
  
  // Data
  const [summary, setSummary] = useState<Summary | null>(_cached?.summary ?? null);
  const [transactions, setTransactions] = useState<Transaction[]>(_cached?.transactions ?? []);
  const [categories, setCategories] = useState<Category[]>(_cached?.categories ?? []);
  const [totalTransactions, setTotalTransactions] = useState(0);
  const [currentPage, setCurrentPage] = useState(1);
  const [totalPages, setTotalPages] = useState(1);
  const [perPage, setPerPage] = useState(50);

  // Filters
  const [period, setPeriod] = useState<'month' | 'quarter' | 'year' | 'all'>('month');
  const [transactionType, setTransactionType] = useState<'all' | 'income' | 'expense'>('all');
  const [searchQuery, setSearchQuery] = useState('');
  const [selectedCategory, setSelectedCategory] = useState<string>('');
  
  // Dialogs
  const [uploadDialogOpen, setUploadDialogOpen] = useState(false);
  const [addTransactionOpen, setAddTransactionOpen] = useState(false);
  const [showExportModal, setShowExportModal] = useState(false);
  const [exportLoading, setExportLoading] = useState(false);
  const [exportPeriodStart, setExportPeriodStart] = useState('');
  const [exportPeriodEnd, setExportPeriodEnd] = useState('');

  // AI Insights
  const [aiInsights, setAiInsights] = useState<{
    loading: boolean;
    data: any | null;
    error: string | null;
  }>({ loading: false, data: null, error: null });
  const [showInsights, setShowInsights] = useState(false);

  // ─── Accounting Integration State ──────────────────────────
  const [xeroStatus, setXeroStatus] = useState<{
    connected: boolean;
    tenant_name?: string;
    last_sync_at?: string;
    connected_at?: string;
  } | null>(null);
  const [xeroSyncing, setXeroSyncing] = useState(false);
  const [dupRefresh, setDupRefresh] = useState(0);   // ACC-1: bumps after each sync to reload the duplicates panel
  const [xeroSyncResult, setXeroSyncResult] = useState<{
    new_transactions: number;
    updated_transactions: number;
    synced_at: string;
  } | null>(null);
  const [xeroLoading, setXeroLoading] = useState(true);
  const [accountingProvider, setAccountingProvider] = useState<string | null>(null);
  const [availableProviders, setAvailableProviders] = useState<any[]>([]);
  const [providersLoading, setProvidersLoading] = useState(true);
  const [connectingProviderId, setConnectingProviderId] = useState<string | null>(null);
  const [snackbar, setSnackbar] = useState<{
    open: boolean;
    message: string;
    severity: 'success' | 'error' | 'info' | 'warning';
  }>({ open: false, message: '', severity: 'info' });
  const [financialSummary, setFinancialSummary] = useState<{
    bank_accounts: Array<{ name: string; balance: number; account_id?: string }>;
    total_bank_balance: number | null;
    profit_and_loss: {
      income: number | null;
      expenses: number | null;
      net_profit: number | null;
      period_start: string | null;
      period_end: string | null;
    };
    invoices: {
      overdue_count: number;
      overdue_amount: number;
      due_count: number;
      due_amount: number;
      total_outstanding: number;
    };
    xero_connected: boolean;
    from_cache?: boolean;
    cached_at?: string;
  } | null>(null);
  const [summaryLoading, setSummaryLoading] = useState(false);

  // ============== Data Fetching ==============

  const fetchSummary = useCallback(async () => {
    try {
      const response = await apiRequest('GET', `/v1/accounting/summary?period=${period}`);
      if (response.ok) {
        const data = await response.json();
        setSummary(data);
        try {
          const prev = getAccountingCache() || {};
          sessionStorage.setItem(ACCT_CACHE_KEY, JSON.stringify({ ...prev, summary: data }));
        } catch {}
      }
    } catch (error) {
      console.error('Failed to fetch summary:', error);
    }
  }, [period]);

  const fetchTransactions = useCallback(async () => {
    try {
      const params = new URLSearchParams();
      if (transactionType !== 'all') params.append('type', transactionType);
      if (searchQuery) params.append('search', searchQuery);
      if (selectedCategory) params.append('category_id', selectedCategory);
      params.append('limit', String(perPage));
      params.append('page', String(currentPage));

      const response = await apiRequest('GET', `/v1/accounting/transactions?${params.toString()}`);
      if (response.ok) {
        const data = await response.json();
        setTransactions(data.transactions);
        setTotalTransactions(data.total);
        setTotalPages(data.total_pages || 1);
        try {
          const prev = getAccountingCache() || {};
          sessionStorage.setItem(ACCT_CACHE_KEY, JSON.stringify({ ...prev, transactions: data.transactions }));
        } catch {}
      }
    } catch (error) {
      console.error('Failed to fetch transactions:', error);
    }
  }, [transactionType, searchQuery, selectedCategory, currentPage, perPage]);

  const fetchCategories = useCallback(async () => {
    try {
      const response = await apiRequest('GET', '/v1/accounting/categories');
      if (response.ok) {
        const data = await response.json();
        setCategories(data.categories);
        try {
          const prev = getAccountingCache() || {};
          sessionStorage.setItem(ACCT_CACHE_KEY, JSON.stringify({ ...prev, categories: data.categories }));
        } catch {}
      }
    } catch (error) {
      console.error('Failed to fetch categories:', error);
    }
  }, []);

  const buildProviderInsights = useCallback(() => {
    const pnl = financialSummary?.profit_and_loss;
    const income = pnl?.income ?? 0;
    const expenses = pnl?.expenses ?? 0;
    const net = pnl?.net_profit ?? (income - expenses);

    const providerLabel = accountingProvider === 'freeagent' ? 'FreeAgent'
      : accountingProvider === 'quickbooks' ? 'QuickBooks' : 'Xero';

    const fmt = (v: number) => `£${Math.abs(v).toLocaleString('en-GB', { minimumFractionDigits: 2 })}`;
    const profitEmoji = net > 0 ? '\u{1F4C8}' : net < 0 ? '\u{1F4C9}' : '\u27A1\uFE0F';

    let summaryText: string;
    if (net > 0) {
      summaryText = `Good news! You're in the green this ${period}. ${profitEmoji} With ${fmt(income)} coming in and ${fmt(expenses)} going out, you're looking at a net profit of ${fmt(net)}. `;
    } else if (net < 0) {
      summaryText = `Let's have a look at the numbers. ${profitEmoji} You've brought in ${fmt(income)} this ${period}, but expenses of ${fmt(expenses)} mean you're running at a loss of ${fmt(Math.abs(net))}. `;
    } else {
      summaryText = `You're breaking even this ${period}. ${profitEmoji} Income of ${fmt(income)} matches your expenses exactly. `;
    }
    summaryText += `These figures are synced live from ${providerLabel}.`;

    const overview = [
      `Total Income: ${fmt(income)}`,
      `Total Expenses: ${fmt(expenses)}`,
      `Net ${net >= 0 ? 'Profit' : 'Loss'}: ${fmt(Math.abs(net))}`,
    ];

    if (financialSummary?.total_bank_balance != null) {
      overview.push(`Bank Balance: ${fmt(financialSummary.total_bank_balance)}`);
    }

    const invoiceInfo = financialSummary?.invoices;
    const spending: string[] = [];
    if (invoiceInfo && invoiceInfo.overdue_count > 0) {
      spending.push(`${invoiceInfo.overdue_count} overdue invoice${invoiceInfo.overdue_count > 1 ? 's' : ''} totalling ${fmt(invoiceInfo.overdue_amount)}`);
    }
    if (invoiceInfo && invoiceInfo.due_count > 0) {
      spending.push(`${invoiceInfo.due_count} invoice${invoiceInfo.due_count > 1 ? 's' : ''} due, worth ${fmt(invoiceInfo.due_amount)}`);
    }
    if (invoiceInfo && invoiceInfo.total_outstanding > 0) {
      spending.push(`Total outstanding: ${fmt(invoiceInfo.total_outstanding)}`);
    }
    if (spending.length === 0) {
      spending.push('No outstanding invoices — all paid up!');
    }

    const suggestions: string[] = [];
    if (net < 0) {
      suggestions.push('Consider reviewing recurring expenses for potential savings');
      suggestions.push('Look for opportunities to increase income streams');
    }
    if (net > 0) {
      suggestions.push('You\'re profitable — consider setting aside some surplus for tax or reinvestment');
    }
    if (invoiceInfo && invoiceInfo.overdue_count > 0) {
      suggestions.push(`Chase up ${invoiceInfo.overdue_count} overdue invoice${invoiceInfo.overdue_count > 1 ? 's' : ''} to improve cash flow`);
    }
    if (suggestions.length === 0) {
      suggestions.push('Keep doing what you\'re doing — your finances look healthy!');
    }

    const dataQuality = [
      `Data source: ${providerLabel} (live sync)`,
      `Covers ${period} period`,
    ];
    if (xeroStatus?.last_sync_at) {
      dataQuality.push(`Transactions last synced: ${new Date(xeroStatus.last_sync_at).toLocaleString('en-GB')}`);
    }

    return { summary: summaryText, overview, spending, suggestions, dataQuality, period, dataSource: providerLabel };
  }, [financialSummary, accountingProvider, period, xeroStatus?.last_sync_at]);

  const fetchAiInsights = async () => {
    setAiInsights({ loading: true, data: null, error: null });
    setShowInsights(true);

    // Always call the backend endpoint — it includes category breakdowns
    try {
      const session = await supabase.auth.getSession();
      const response = await fetch(
        `${config.apiBaseUrl}/v1/accounting/ai-insights?period=${period}`,
        {
          headers: {
            'Authorization': `Bearer ${session.data.session?.access_token}`
          }
        }
      );
      
      if (response.ok) {
        const data = await response.json();
        const providerLabel = accountingProvider === 'freeagent' ? 'FreeAgent'
          : accountingProvider === 'quickbooks' ? 'QuickBooks'
          : accountingProvider === 'xero' ? 'Xero' : 'manual_upload';
        data.dataSource = providerLabel;
        setAiInsights({ loading: false, data, error: null });
      } else {
        // Fall back to frontend-built insights if the backend fails
        if ((xeroStatus?.connected || !!accountingProvider) && financialSummary) {
          const data = buildProviderInsights();
          setAiInsights({ loading: false, data, error: null });
        } else {
          setAiInsights({ loading: false, data: null, error: 'Failed to generate insights' });
        }
      }
    } catch (error) {
      // Fall back to frontend-built insights
      if ((xeroStatus?.connected || !!accountingProvider) && financialSummary) {
        const data = buildProviderInsights();
        setAiInsights({ loading: false, data, error: null });
      } else {
        setAiInsights({ loading: false, data: null, error: 'Failed to connect to AI service' });
      }
    }
  };

  useEffect(() => {
    const hasCachedData = !!(summary || transactions.length);
    const loadData = async () => {
      if (!hasCachedData) setLoading(true);
      await Promise.all([fetchSummary(), fetchTransactions(), fetchCategories()]);
      setLoading(false);
    };
    loadData();
  }, []);

  // Refresh when period changes
  useEffect(() => {
    fetchSummary();
  }, [period]);

  // Reset to page 1 when filters change
  useEffect(() => {
    setCurrentPage(1);
  }, [transactionType, searchQuery, selectedCategory]);

  // Refresh transactions when filters or page change
  useEffect(() => {
    const timer = setTimeout(() => {
      fetchTransactions();
    }, 300);
    return () => clearTimeout(timer);
  }, [transactionType, searchQuery, selectedCategory, currentPage, perPage]);

  // ─── Check accounting connection status on mount ────────────
  useEffect(() => {
    const checkAccountingStatus = async () => {
      try {
        setXeroLoading(true);

        // Try the provider-agnostic endpoint first
        try {
          const resp = await apiRequest('GET', '/v1/accounting/connection/status');
          if (resp.ok) {
            const data = await resp.json();
            if (data.connected) {
              setXeroStatus({
                connected: true,
                tenant_name: data.tenant_name,
                last_sync_at: data.last_sync_at,
              });
              setAccountingProvider(data.provider);
              return;
            }
          }
        } catch {
          // New endpoint may not be deployed yet — fall back to Xero-specific
        }

        // Fallback: try existing Xero-specific endpoint
        try {
          const resp = await apiRequest('GET', '/v1/accounting/xero/status');
          if (resp.ok) {
            const data = await resp.json();
            setXeroStatus(data);
            if (data.connected) setAccountingProvider('xero');
          }
        } catch {
          // Neither connected
        }
      } finally {
        setXeroLoading(false);
      }
    };
    checkAccountingStatus();
  }, []);

  // ─── Fetch available providers on mount ────────────────────
  useEffect(() => {
    const fetchProviders = async () => {
      try {
        setProvidersLoading(true);
        const resp = await apiRequest('GET', '/v1/accounting/providers');
        if (resp.ok) {
          setAvailableProviders(await resp.json());
          return;
        }
      } catch {
        // endpoint not available
      }
      // Fallback: just show Xero
      setAvailableProviders([{
        id: 'xero',
        name: 'Xero',
        description: 'Cloud accounting software for small businesses. Popular in the UK, Australia, and New Zealand.',
        is_available: true,
        is_configured: true,
      }]);
      setProvidersLoading(false);
    };
    fetchProviders().finally(() => setProvidersLoading(false));
  }, []);

  // ─── Check for OAuth redirect result on mount ──────────────
  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const orgName = params.get('org');

    const providerKeys = ['xero', 'freeagent', 'quickbooks'] as const;
    for (const key of providerKeys) {
      const result = params.get(key);
      if (result === 'connected') {
        const label = key === 'freeagent' ? 'FreeAgent' : key === 'quickbooks' ? 'QuickBooks' : 'Xero';
        setSnackbar({
          open: true,
          message: orgName
            ? `Successfully connected to ${orgName} via ${label}. Syncing transactions...`
            : `Successfully connected to ${label}. Syncing transactions...`,
          severity: 'success',
        });
        window.history.replaceState({}, '', window.location.pathname);
        setXeroStatus({ connected: true, tenant_name: orgName || label });
        setAccountingProvider(key);
        return;
      }
    }

    // Handle error from any provider
    const errorParam = params.get('error');
    const xeroError = params.get('xero');
    if (errorParam || xeroError === 'error') {
      const reason = params.get('reason') || errorParam || 'unknown';
      setSnackbar({
        open: true,
        message: `Could not connect accounting software (${reason}). Please try again.`,
        severity: 'error',
      });
      window.history.replaceState({}, '', window.location.pathname);
    }
  }, []);

  // ─── Auto-sync when connected (once daily) ──────────────────
  useEffect(() => {
    if (!xeroStatus?.connected || xeroSyncing || xeroLoading) return;

    const SYNC_KEY = 'bh_xero_accounting_last_sync';
    const lastSync = localStorage.getItem(SYNC_KEY);
    if (lastSync) {
      const hoursSince = (Date.now() - new Date(lastSync).getTime()) / (1000 * 60 * 60);
      if (hoursSince < 4) return;
    }

    const autoSync = async () => {
      const providerLabel = accountingProvider === 'freeagent' ? 'FreeAgent'
        : accountingProvider === 'quickbooks' ? 'QuickBooks' : 'Xero';
      try {
        setXeroSyncing(true);

        let response: Response | null = null;
        try { response = await apiRequest('POST', '/v1/accounting/sync-all'); } catch { /* fallback */ }
        if (!response || !response.ok) {
          if (accountingProvider && accountingProvider !== 'xero') {
            try { response = await apiRequest('POST', `/v1/accounting/${accountingProvider}/sync`); } catch { /* fallback */ }
          }
          if (!response || !response.ok) {
            response = await apiRequest('POST', '/v1/accounting/xero/sync');
          }
        }

        if (response.ok) {
          const result = await response.json();
          setXeroSyncResult(result);
          localStorage.setItem(SYNC_KEY, new Date().toISOString());

          if (result.synced_at) setXeroStatus(prev => prev ? { ...prev, last_sync_at: result.synced_at } : prev);
          setDupRefresh(n => n + 1);
          fetchFinancialSummary();

          const said = syncMessage(result, providerLabel);
          if (said.severity !== 'success' || result.new_transactions > 0 || result.updated_transactions > 0) {
            setSnackbar({ open: true, ...said });   // ACC-1: a failed background sync is never silent
          }
          fetchTransactions();
          fetchSummary();
        } else if (response.status === 401) {
          setXeroStatus({ connected: false });
          setAccountingProvider(null);
          setSnackbar({
            open: true,
            message: `${providerLabel} connection expired. Please reconnect your account.`,
            severity: 'error',
          });
        }
      } catch (error) {
        console.error('Auto-sync failed:', error);
      } finally {
        setXeroSyncing(false);
      }
    };

    autoSync();
  }, [xeroStatus?.connected, xeroLoading]);

  // ─── Fetch financial summary (runs on mount) ────────────────
  const fetchFinancialSummary = useCallback(async () => {
    try {
      setSummaryLoading(true);
      const response = await apiRequest('GET', '/v1/accounting/xero/financial-summary');
      if (response.ok) {
        const data = await response.json();
        setFinancialSummary(data);
      }
    } catch (error) {
      console.error('Failed to fetch financial summary:', error);
    } finally {
      setSummaryLoading(false);
    }
  }, []);

  useEffect(() => {
    fetchFinancialSummary();
  }, [fetchFinancialSummary]);

  // ============== Handlers ==============

  const handleDeleteTransaction = async (id: string) => {
    if (!confirm('Are you sure you want to delete this transaction?')) return;
    
    try {
      const response = await apiRequest('DELETE', `/v1/accounting/transactions/${id}`);
      if (response.ok) {
        fetchTransactions();
        fetchSummary();
      }
    } catch (error) {
      console.error('Failed to delete transaction:', error);
    }
  };

  const handleImportComplete = () => {
    setUploadDialogOpen(false);
    setCurrentPage(1);
    fetchTransactions();
    fetchSummary();
  };

  // ─── Xero Handlers ─────────────────────────────────────────

  const connectProvider = async (providerId: string) => {
    try {
      setConnectingProviderId(providerId);
      const response = await apiRequest('GET', `/v1/oauth/${providerId}`);
      if (response.ok) {
        const data = await response.json();
        window.location.href = data.url;
      } else {
        const label = providerId === 'freeagent' ? 'FreeAgent' : providerId === 'quickbooks' ? 'QuickBooks' : 'Xero';
        setSnackbar({
          open: true,
          message: `Failed to start ${label} connection. Please try again.`,
          severity: 'error',
        });
      }
    } catch (error) {
      console.error(`Failed to start ${providerId} OAuth:`, error);
      setSnackbar({
        open: true,
        message: 'Failed to connect accounting software. Please try again.',
        severity: 'error',
      });
    } finally {
      setConnectingProviderId(null);
    }
  };

  const syncXeroNow = async () => {
    if (xeroSyncing) return;
    const providerLabel = accountingProvider === 'freeagent' ? 'FreeAgent'
      : accountingProvider === 'quickbooks' ? 'QuickBooks' : 'Xero';

    try {
      setXeroSyncing(true);

      let response: Response | null = null;
      try { response = await apiRequest('POST', '/v1/accounting/sync-all'); } catch { /* fallback */ }
      if (!response || !response.ok) {
        if (accountingProvider && accountingProvider !== 'xero') {
          try { response = await apiRequest('POST', `/v1/accounting/${accountingProvider}/sync`); } catch { /* fallback */ }
        }
        if (!response || !response.ok) {
          response = await apiRequest('POST', '/v1/accounting/xero/sync');
        }
      }

      if (response.ok) {
        const result = await response.json();
        setXeroSyncResult(result);

        if (result.synced_at) {   // ACC-1: only a complete sync moves "last synced"
          setXeroStatus(prev => prev ? { ...prev, last_sync_at: result.synced_at } : prev);
        }
        setDupRefresh(n => n + 1);

        fetchFinancialSummary();

        // ACC-1: every outcome said plainly, including a failed or partial sync.
        setSnackbar({ open: true, ...syncMessage(result, providerLabel) });
        fetchTransactions();
        fetchSummary();
      } else {
        const errorData = await response.json().catch(() => ({}));
        setSnackbar({
          open: true,
          message: errorData.detail || `Failed to sync with ${providerLabel}. Please try again.`,
          severity: 'error',
        });
      }
    } catch (error) {
      console.error('Manual sync failed:', error);
      setSnackbar({
        open: true,
        message: `Failed to sync with ${providerLabel}. Please try again.`,
        severity: 'error',
      });
    } finally {
      setXeroSyncing(false);
    }
  };

  const disconnectXero = async () => {
    const providerLabel = accountingProvider === 'freeagent' ? 'FreeAgent'
      : accountingProvider === 'quickbooks' ? 'QuickBooks' : 'Xero';
    if (!confirm(`Disconnect ${providerLabel}? Previously synced transactions will be preserved.`)) return;
    try {
      // Try generic disconnect first, then fall back to Xero-specific
      let ok = false;
      try {
        const resp = await apiRequest('POST', '/v1/accounting/disconnect');
        ok = resp.ok;
      } catch { /* fallback below */ }
      if (!ok) {
        const resp = await apiRequest('POST', '/v1/accounting/xero/disconnect');
        ok = resp.ok;
      }
      if (ok) {
        setXeroStatus({ connected: false });
        setXeroSyncResult(null);
        setAccountingProvider(null);
        setSnackbar({
          open: true,
          message: `${providerLabel} disconnected. Your previously synced transactions are preserved.`,
          severity: 'info',
        });
      }
    } catch (error) {
      console.error('Failed to disconnect:', error);
    }
  };

  // ─── Export Accountant Pack ─────────────────────────────────
  const handleExportAccountantPack = async () => {
    try {
      setExportLoading(true);
      const params = new URLSearchParams();
      if (exportPeriodStart) params.append('period_start', exportPeriodStart);
      if (exportPeriodEnd) params.append('period_end', exportPeriodEnd);

      const session = await supabase.auth.getSession();
      const response = await fetch(
        `${config.apiBaseUrl}/v1/accounting/export/accountant-pack?${params.toString()}`,
        {
          headers: {
            Authorization: `Bearer ${session.data.session?.access_token}`,
          },
        }
      );

      if (!response.ok) throw new Error('Failed to generate accountant pack');

      const contentDisposition = response.headers.get('Content-Disposition');
      let filename = 'accountant-pack.xlsx';
      if (contentDisposition) {
        const match = contentDisposition.match(/filename="(.+)"/);
        if (match) filename = match[1];
      }

      const blob = await response.blob();
      const url = window.URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = filename;
      document.body.appendChild(a);
      a.click();
      window.URL.revokeObjectURL(url);
      a.remove();

      setShowExportModal(false);
      setSnackbar({ open: true, message: 'Accountant pack downloaded!', severity: 'success' });
    } catch (error) {
      console.error('Export failed:', error);
      setSnackbar({ open: true, message: 'Failed to generate accountant pack. Please try again.', severity: 'error' });
    } finally {
      setExportLoading(false);
    }
  };

  // ─── Helper Functions ──────────────────────────────────────
  const formatCurrency = (amount: number | null, showSign: boolean = false): string => {
    if (amount === null || amount === undefined) return '—';
    const prefix = showSign && amount > 0 ? '+' : '';
    return `${prefix}£${Math.abs(amount).toLocaleString('en-GB', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
  };

  // ============== Render ==============

  if (loading) {
    return (
      <Box sx={{ display: 'flex', justifyContent: 'center', alignItems: 'center', height: embedded ? '40vh' : '100vh' }}>
        <LoadingMessage
          messages={["Analysing your business finances in depth...", "Calculating profit, loss, and cash flow...", "Taking my time to ensure accuracy — nearly there!"]}
          icon="💷"
        />
      </Box>
    );
  }

  return (
    <Box sx={{ bgcolor: embedded ? 'transparent' : 'grey.50', minHeight: embedded ? 'auto' : '100vh' }}>
      {/* Header */}
      {!embedded && (
        <Box sx={{ bgcolor: 'white', borderBottom: 1, borderColor: 'divider', py: 2, px: 3 }}>
          <Container maxWidth="xl">
            <Box sx={{ display: 'flex', alignItems: 'center', gap: 2 }}>
              <IconButton onClick={() => navigate('/dashboard')}>
                <ArrowBackIcon />
              </IconButton>
              <Box sx={{ flex: 1 }}>
                <Typography variant="h5" fontWeight={600}>
                  Accounting
                </Typography>
                <Typography variant="body2" color="text.secondary">
                  Track income, expenses, and financial insights
                </Typography>
              </Box>
              <Button
                variant="outlined"
                startIcon={<FileDownloadIcon />}
                onClick={() => setShowExportModal(true)}
                sx={{ mr: 1 }}
              >
                Export Accountant Pack
              </Button>
              <Button
                variant="outlined"
                startIcon={<UploadIcon />}
                onClick={() => setUploadDialogOpen(true)}
                sx={{ mr: 1 }}
              >
                Import Spreadsheet
              </Button>
              <Button
                variant="contained"
                startIcon={<AddIcon />}
                onClick={() => setAddTransactionOpen(true)}
              >
                Add Transaction
              </Button>
            </Box>
          </Container>
        </Box>
      )}

      {embedded && (
        <Box sx={{ display: 'flex', gap: 1, mb: 2, flexWrap: 'wrap' }}>
          <Button
            variant="outlined"
            size="small"
            startIcon={<FileDownloadIcon />}
            onClick={() => setShowExportModal(true)}
          >
            Export
          </Button>
          <Button
            variant="outlined"
            size="small"
            startIcon={<UploadIcon />}
            onClick={() => setUploadDialogOpen(true)}
          >
            Import
          </Button>
          <Button
            variant="contained"
            size="small"
            startIcon={<AddIcon />}
            onClick={() => setAddTransactionOpen(true)}
          >
            Add Transaction
          </Button>
        </Box>
      )}

      <Container maxWidth="xl" sx={{ py: embedded ? 0 : 3, px: embedded ? '0 !important' : undefined }}>
        {/* Period Filter */}
        <Box sx={{ mb: 3, display: 'flex', gap: 1 }}>
          {(['month', 'quarter', 'year', 'all'] as const).map((p) => (
            <Chip
              key={p}
              label={p === 'month' ? 'This Month' : p === 'quarter' ? 'This Quarter' : p === 'year' ? 'This Year' : 'All Time'}
              onClick={() => setPeriod(p)}
              color={period === p ? 'primary' : 'default'}
              variant={period === p ? 'filled' : 'outlined'}
            />
          ))}
        </Box>

        {/* ─── Xero Connection Banner ─────────────────────────────── */}
        {!xeroLoading && (
          <>
            {xeroStatus?.connected ? (
              // CONNECTED STATE — green status bar
              <Paper
                elevation={0}
                sx={{
                  mb: 3,
                  p: 2,
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'space-between',
                  bgcolor: 'success.50',
                  border: '1px solid',
                  borderColor: 'success.200',
                  borderRadius: 2,
                }}
              >
                <Box sx={{ display: 'flex', alignItems: 'center', gap: 2 }}>
                  <Box
                    sx={{
                      width: 40,
                      height: 40,
                      borderRadius: '50%',
                      bgcolor: 'success.100',
                      display: 'flex',
                      alignItems: 'center',
                      justifyContent: 'center',
                    }}
                  >
                    <CheckCircleOutlineIcon sx={{ color: 'success.main' }} />
                  </Box>
                  <Box>
                    <Typography variant="body1" fontWeight={600} color="success.dark">
                      Connected to {xeroStatus.tenant_name || 'Xero'}
                      {accountingProvider && accountingProvider !== 'xero' && (
                        <span className="accounting-provider-badge">
                          via {accountingProvider === 'freeagent' ? 'FreeAgent' : 'QuickBooks'}
                        </span>
                      )}
                    </Typography>
                    <Typography variant="body2" color="success.main">
                      {xeroSyncing 
                        ? 'Syncing transactions...' 
                        : xeroStatus.last_sync_at 
                          ? `Transactions last synced: ${new Date(xeroStatus.last_sync_at).toLocaleString()}`
                          : 'Not yet synced'
                      }
                      {xeroSyncResult && !xeroSyncing && xeroSyncResult.new_transactions > 0 && (
                        <Box component="span" sx={{ ml: 1, fontWeight: 600 }}>
                          · {xeroSyncResult.new_transactions} new transactions
                        </Box>
                      )}
                    </Typography>
                  </Box>
                </Box>
                <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
                  <Button
                    size="small"
                    variant="outlined"
                    onClick={syncXeroNow}
                    disabled={xeroSyncing}
                    startIcon={xeroSyncing ? <CircularProgress size={16} /> : <SyncIcon />}
                    sx={{
                      borderColor: 'success.main',
                      color: 'success.dark',
                      '&:hover': {
                        borderColor: 'success.dark',
                        bgcolor: 'success.50',
                      },
                    }}
                  >
                    {xeroSyncing ? 'Syncing...' : 'Sync Now'}
                  </Button>
                  <Button
                    size="small"
                    onClick={disconnectXero}
                    startIcon={<LinkOffIcon />}
                    sx={{ color: 'text.secondary', '&:hover': { color: 'error.main' } }}
                  >
                    Disconnect
                  </Button>
                </Box>
              </Paper>
            ) : (
              // NOT CONNECTED STATE — provider selection
              <Paper elevation={0} sx={{ mb: 3, border: '1px solid', borderColor: 'neutral.200', borderRadius: 2 }}>
                <ProviderSelector
                  providers={availableProviders}
                  loading={providersLoading}
                  connectingId={connectingProviderId}
                  onConnect={connectProvider}
                />
              </Paper>
            )}
          </>
        )}

        {/* ─── Financial Summary Header (from Xero + Invoices) ─── */}
        {financialSummary && (xeroStatus?.connected || financialSummary.invoices.total_outstanding > 0) && (
          <Grid container spacing={2} sx={{ mb: 3 }}>
            {/* Bank Balance Card */}
            <Grid size={{ xs: 12, sm: 6, lg: 3 }}>
              <Card sx={{ height: '100%' }}>
                <CardContent>
                  <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', mb: 1 }}>
                    <Typography variant="body2" color="text.secondary" fontWeight={500}>
                      Bank Balance
                    </Typography>
                    <AccountBalanceIcon sx={{ color: 'primary.main', fontSize: 20 }} />
                  </Box>
                  {summaryLoading ? (
                    <Box sx={{ height: 32, width: 100, bgcolor: 'grey.200', borderRadius: 1, animation: 'pulse 1.5s infinite' }} />
                  ) : financialSummary.total_bank_balance !== null ? (
                    <>
                      <Typography 
                        variant="h5" 
                        fontWeight={700}
                        color={financialSummary.total_bank_balance >= 0 ? 'text.primary' : 'error.main'}
                      >
                        {formatCurrency(financialSummary.total_bank_balance)}
                      </Typography>
                      {financialSummary.bank_accounts.length > 1 && (
                        <Typography variant="caption" color="text.secondary">
                          {financialSummary.bank_accounts.length} accounts
                        </Typography>
                      )}
                      {financialSummary.bank_accounts.length === 1 && (
                        <Typography variant="caption" color="text.secondary">
                          {financialSummary.bank_accounts[0].name}
                        </Typography>
                      )}
                    </>
                  ) : xeroStatus?.connected ? (
                    <Typography variant="body2" color="text.secondary">
                      Sync failed — try Sync Now
                    </Typography>
                  ) : (
                    <Typography variant="body2" color="text.secondary">
                      Connect accounting to see balance
                    </Typography>
                  )}
                </CardContent>
              </Card>
            </Grid>

            {/* Monthly P&L Card */}
            <Grid size={{ xs: 12, sm: 6, lg: 3 }}>
              <Card sx={{ height: '100%' }}>
                <CardContent>
                  <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', mb: 1 }}>
                    <Typography variant="body2" color="text.secondary" fontWeight={500}>
                      Monthly P&L
                    </Typography>
                    <TrendingUpIcon sx={{ color: 'success.main', fontSize: 20 }} />
                  </Box>
                  {summaryLoading ? (
                    <Box sx={{ height: 32, width: 100, bgcolor: 'grey.200', borderRadius: 1, animation: 'pulse 1.5s infinite' }} />
                  ) : financialSummary.profit_and_loss.net_profit !== null ? (
                    <>
                      <Typography 
                        variant="h5" 
                        fontWeight={700}
                        color={financialSummary.profit_and_loss.net_profit >= 0 ? 'success.main' : 'error.main'}
                      >
                        {formatCurrency(financialSummary.profit_and_loss.net_profit, true)}
                      </Typography>
                      <Typography variant="caption" color="text.secondary">
                        {formatCurrency(financialSummary.profit_and_loss.income)} in · {formatCurrency(financialSummary.profit_and_loss.expenses)} out
                      </Typography>
                    </>
                  ) : xeroStatus?.connected ? (
                    <Typography variant="body2" color="text.secondary">
                      Sync failed — try Sync Now
                    </Typography>
                  ) : (
                    <Typography variant="body2" color="text.secondary">
                      Connect accounting to see P&L
                    </Typography>
                  )}
                </CardContent>
              </Card>
            </Grid>

            {/* Cash Flow Card */}
            <Grid size={{ xs: 12, sm: 6, lg: 3 }}>
              <Card sx={{ height: '100%' }}>
                <CardContent>
                  <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', mb: 1 }}>
                    <Typography variant="body2" color="text.secondary" fontWeight={500}>
                      Cash Flow
                    </Typography>
                    <RefreshIcon sx={{ color: 'secondary.main', fontSize: 20 }} />
                  </Box>
                  {summaryLoading ? (
                    <Box sx={{ height: 48, width: '100%', bgcolor: 'grey.200', borderRadius: 1, animation: 'pulse 1.5s infinite' }} />
                  ) : financialSummary.profit_and_loss.income !== null ? (
                    <Box sx={{ mt: 1 }}>
                      <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', mb: 0.5 }}>
                        <Typography variant="body2" color="success.main">Money in</Typography>
                        <Typography variant="body2" fontWeight={600} color="success.main">
                          {formatCurrency(financialSummary.profit_and_loss.income)}
                        </Typography>
                      </Box>
                      <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
                        <Typography variant="body2" color="error.main">Money out</Typography>
                        <Typography variant="body2" fontWeight={600} color="error.main">
                          {formatCurrency(financialSummary.profit_and_loss.expenses)}
                        </Typography>
                      </Box>
                      <Typography variant="caption" color="text.secondary" sx={{ mt: 0.5, display: 'block' }}>
                        This month
                      </Typography>
                    </Box>
                  ) : xeroStatus?.connected ? (
                    <Typography variant="body2" color="text.secondary">
                      Sync failed — try Sync Now
                    </Typography>
                  ) : (
                    <Typography variant="body2" color="text.secondary">
                      Connect accounting to see cash flow
                    </Typography>
                  )}
                </CardContent>
              </Card>
            </Grid>

            {/* Outstanding Invoices Card — clickable, navigates to Invoices tab */}
            <Grid size={{ xs: 12, sm: 6, lg: 3 }}>
              <Card
                sx={{
                  height: '100%',
                  cursor: 'pointer',
                  transition: 'box-shadow 0.2s, border-color 0.2s',
                  '&:hover': { boxShadow: 4, borderColor: 'primary.light' },
                }}
                onClick={() => navigate('/app?tab=invoices')}
              >
                <CardContent>
                  <Box sx={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', mb: 1 }}>
                    <Typography variant="body2" color="text.secondary" fontWeight={500}>
                      Invoices Due
                    </Typography>
                    <ReceiptIcon sx={{ color: 'warning.main', fontSize: 20 }} />
                  </Box>
                  {summaryLoading ? (
                    <Box sx={{ height: 32, width: 100, bgcolor: 'grey.200', borderRadius: 1, animation: 'pulse 1.5s infinite' }} />
                  ) : (
                    <>
                      <Typography variant="h5" fontWeight={700} color="text.primary">
                        {formatCurrency(financialSummary.invoices.total_outstanding)}
                      </Typography>
                      <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, mt: 0.5, flexWrap: 'wrap' }}>
                        {financialSummary.invoices.overdue_count > 0 && (
                          <Chip 
                            label={`${financialSummary.invoices.overdue_count} overdue`} 
                            size="small" 
                            color="error" 
                            variant="outlined"
                            sx={{ height: 20, fontSize: '0.7rem' }}
                          />
                        )}
                        {financialSummary.invoices.due_count > 0 && (
                          <Chip 
                            label={`${financialSummary.invoices.due_count} due`} 
                            size="small" 
                            color="warning" 
                            variant="outlined"
                            sx={{ height: 20, fontSize: '0.7rem' }}
                          />
                        )}
                        {financialSummary.invoices.total_outstanding === 0 && (
                          <Typography variant="caption" color="success.main">All paid up!</Typography>
                        )}
                      </Box>
                      <Typography variant="caption" color="primary.main" sx={{ mt: 1, display: 'block' }}>
                        View invoices →
                      </Typography>
                    </>
                  )}
                </CardContent>
              </Card>
            </Grid>
          </Grid>
        )}

        {/* Summary Cards — use Xero financial summary when available, fall back to local */}
        <Grid container spacing={3} sx={{ mb: 3 }}>
          {(() => {
            const pnl = financialSummary?.profit_and_loss;
            const income = pnl?.income ?? summary?.totals.income ?? 0;
            const expenses = pnl?.expenses ?? summary?.totals.expense ?? 0;
            const net = pnl?.net_profit ?? summary?.totals.net ?? (income - expenses);
            return (
              <>
                <Grid size={{ xs: 12, md: 4 }}>
                  <Card sx={{ height: '100%' }}>
                    <CardContent>
                      <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, mb: 1 }}>
                        <TrendingUpIcon color="success" />
                        <Typography variant="subtitle2" color="text.secondary">
                          Total Income
                        </Typography>
                      </Box>
                      <Typography variant="h4" color="success.main" fontWeight={600}>
                        £{income.toLocaleString('en-GB', { minimumFractionDigits: 2 })}
                      </Typography>
                    </CardContent>
                  </Card>
                </Grid>
                <Grid size={{ xs: 12, md: 4 }}>
                  <Card sx={{ height: '100%' }}>
                    <CardContent>
                      <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, mb: 1 }}>
                        <TrendingDownIcon color="error" />
                        <Typography variant="subtitle2" color="text.secondary">
                          Total Expenses
                        </Typography>
                      </Box>
                      <Typography variant="h4" color="error.main" fontWeight={600}>
                        £{expenses.toLocaleString('en-GB', { minimumFractionDigits: 2 })}
                      </Typography>
                    </CardContent>
                  </Card>
                </Grid>
                <Grid size={{ xs: 12, md: 4 }}>
                  <Card sx={{ height: '100%' }}>
                    <CardContent>
                      <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, mb: 1 }}>
                        <AccountBalanceIcon color="primary" />
                        <Typography variant="subtitle2" color="text.secondary">
                          Net Profit/Loss
                        </Typography>
                      </Box>
                      <Typography
                        variant="h4"
                        fontWeight={600}
                        color={net >= 0 ? 'success.main' : 'error.main'}
                      >
                        {net >= 0 ? '+' : ''}
                        £{net.toLocaleString('en-GB', { minimumFractionDigits: 2 })}
                      </Typography>
                    </CardContent>
                  </Card>
                </Grid>
              </>
            );
          })()}
        </Grid>

        {/* Data source indicator */}
        <Box sx={{ display: 'flex', justifyContent: 'flex-end', mb: 2, mt: -1 }}>
          <span style={{
            fontSize: 11,
            color: 'hsl(var(--muted-foreground))',
            display: 'flex',
            alignItems: 'center',
            gap: 6,
          }}>
            {xeroLoading && !xeroStatus ? (
              <>Checking connection…</>
            ) : (xeroStatus?.connected || !!accountingProvider) ? (
              <>
                <span style={{ width: 6, height: 6, borderRadius: '50%', background: '#2dd48c', flexShrink: 0 }} />
                Synced with {accountingProvider === 'freeagent' ? 'FreeAgent' : accountingProvider === 'quickbooks' ? 'QuickBooks' : 'Xero'}
              </>
            ) : (
              <>
                <span style={{ width: 6, height: 6, borderRadius: '50%', background: '#fbbf24', flexShrink: 0 }} />
                Based on uploaded data
              </>
            )}
          </span>
        </Box>

        {/* Tabs */}
        <Tabs value={activeTab} onChange={(_, v) => setActiveTab(v)} sx={{ mb: 3 }}>
          <Tab label="Overview" />
          <Tab label={`Transactions (${totalTransactions})`} />
          <Tab label="Categories" />
        </Tabs>

        {/* Tab Content */}
        {activeTab === 0 && (
          <>
            {/* AI Insights Button */}
            <Box sx={{ display: 'flex', justifyContent: 'flex-end', mb: 2 }}>
              <Button
                variant="contained"
                onClick={fetchAiInsights}
                disabled={aiInsights.loading}
                startIcon={
                  aiInsights.loading ? (
                    <CircularProgress size={20} color="inherit" />
                  ) : (
                    <Box
                      component="img"
                      src="/aria-avatar-160.webp"
                      srcSet="/aria-avatar-160.webp 160w, /aria-avatar-320.webp 320w, /aria-avatar-640.jpg 640w"
                      sizes="24px"
                      sx={{ width: 24, height: 24, borderRadius: '50%' }}
                    />
                  )
                }
                sx={{
                  background: 'linear-gradient(135deg, var(--color-aria-500) 0%, var(--color-aria-600) 100%)',
                  textTransform: 'none',
                  borderRadius: '9999px',
                  px: 3,
                  py: 1,
                  fontWeight: 600,
                  fontSize: '0.8125rem',
                  boxShadow: '0 4px 14px rgba(139,92,246,0.25)',
                  transition: 'all 150ms cubic-bezier(0.4,0,0.2,1)',
                  '&:hover': {
                    background: 'linear-gradient(135deg, var(--color-aria-600) 0%, #6D28D9 100%)',
                    boxShadow: '0 6px 20px rgba(139,92,246,0.35)',
                    transform: 'translateY(-1px)',
                  },
                }}
              >
                {aiInsights.loading ? 'Analyzing...' : `Get AI Insights from ${assistantName}`}
              </Button>
            </Box>

            {/* AI Insights Panel */}
            {showInsights && (
              <Paper 
                elevation={0} 
                sx={{ 
                  p: 3, 
                  mb: 3, 
                  border: '1px solid var(--color-aria-100)',
                  borderRadius: '12px',
                  background: 'linear-gradient(135deg, rgba(245,243,255,0.5) 0%, rgba(237,233,254,0.3) 100%)',
                  boxShadow: 'var(--shadow-sm)',
                }}
              >
                {aiInsights.loading && (
                  <Box sx={{ display: 'flex', alignItems: 'center', gap: 2 }}>
                    <CircularProgress size={24} />
                    <Typography>{assistantName} is analyzing your finances...</Typography>
                  </Box>
                )}
                
                {aiInsights.error && (
                  <Alert severity="error" onClose={() => setShowInsights(false)}>
                    {aiInsights.error}
                  </Alert>
                )}
                
                {aiInsights.data && (
                  <Box>
                    {/* Header with Aria */}
                    <Box sx={{ display: 'flex', alignItems: 'center', gap: 2, mb: 3 }}>
                      <Box
                        component="img"
                        src="/aria-avatar-160.webp"
                        srcSet="/aria-avatar-160.webp 160w, /aria-avatar-320.webp 320w, /aria-avatar-640.jpg 640w"
                        sizes="48px"
                        sx={{ width: 48, height: 48, borderRadius: '50%', border: '2px solid #6366f1' }}
                      />
                      <Box>
                        <Typography variant="h6" fontWeight={600}>{assistantName}'s Financial Insights</Typography>
                        <Typography variant="body2" color="text.secondary">
                          Analysis for {summary?.period?.label || period}
                        </Typography>
                        {aiInsights.data?.dataSource && (
                          <span style={{
                            fontSize: 11,
                            color: 'hsl(var(--muted-foreground))',
                            display: 'flex',
                            alignItems: 'center',
                            gap: 6,
                            marginTop: 4,
                          }}>
                            {aiInsights.data.dataSource !== 'manual_upload' ? (
                              <>
                                <span style={{ width: 6, height: 6, borderRadius: '50%', background: '#2dd48c', flexShrink: 0 }} />
                                Synced with {aiInsights.data.dataSource}
                              </>
                            ) : (
                              <>
                                <span style={{ width: 6, height: 6, borderRadius: '50%', background: '#fbbf24', flexShrink: 0 }} />
                                Based on uploaded data
                              </>
                            )}
                          </span>
                        )}
                      </Box>
                      <IconButton 
                        onClick={() => setShowInsights(false)} 
                        sx={{ ml: 'auto' }}
                        size="small"
                      >
                        <CloseIcon />
                      </IconButton>
                    </Box>
                    
                    {/* Summary Paragraph with Personality */}
                    <Paper sx={{ p: 2, mb: 3, bgcolor: 'background.default' }}>
                      <Typography variant="body1" sx={{ lineHeight: 1.8 }}>
                        {aiInsights.data.summary}
                      </Typography>
                    </Paper>
                    
                    {/* Structured Sections */}
                    <Grid container spacing={2}>
                      {/* Financial Overview */}
                      <Grid size={{ xs: 12, md: 6 }}>
                        <Paper sx={{ p: 2, height: '100%' }}>
                          <Typography variant="subtitle1" fontWeight={600} gutterBottom sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
                            📊 Financial Overview
                          </Typography>
                          <Box sx={{ display: 'flex', flexDirection: 'column', gap: 1 }}>
                            {aiInsights.data.overview?.map((item: string, i: number) => (
                              <Typography key={i} variant="body2">• {item}</Typography>
                            ))}
                          </Box>
                        </Paper>
                      </Grid>
                      
                      {/* Spending Analysis */}
                      <Grid size={{ xs: 12, md: 6 }}>
                        <Paper sx={{ p: 2, height: '100%' }}>
                          <Typography variant="subtitle1" fontWeight={600} gutterBottom sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
                            💸 Spending Analysis
                          </Typography>
                          <Box sx={{ display: 'flex', flexDirection: 'column', gap: 1 }}>
                            {aiInsights.data.spending?.map((item: string, i: number) => (
                              <Typography key={i} variant="body2">• {item}</Typography>
                            ))}
                          </Box>
                        </Paper>
                      </Grid>
                      
                      {/* Suggestions */}
                      <Grid size={{ xs: 12, md: 6 }}>
                        <Paper sx={{ p: 2, height: '100%', borderLeft: '3px solid #10B981' }}>
                          <Typography variant="subtitle1" fontWeight={600} gutterBottom sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
                            💡 Suggestions
                          </Typography>
                          <Box sx={{ display: 'flex', flexDirection: 'column', gap: 1 }}>
                            {aiInsights.data.suggestions?.map((item: string, i: number) => (
                              <Typography key={i} variant="body2">• {item}</Typography>
                            ))}
                          </Box>
                        </Paper>
                      </Grid>
                      
                      {/* Data Quality */}
                      <Grid size={{ xs: 12, md: 6 }}>
                        <Paper sx={{ p: 2, height: '100%', borderLeft: '3px solid #F59E0B' }}>
                          <Typography variant="subtitle1" fontWeight={600} gutterBottom sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
                            ⚠️ Data Quality
                          </Typography>
                          <Box sx={{ display: 'flex', flexDirection: 'column', gap: 1 }}>
                            {aiInsights.data.dataQuality?.map((item: string, i: number) => (
                              <Typography key={i} variant="body2">• {item}</Typography>
                            ))}
                          </Box>
                        </Paper>
                      </Grid>
                    </Grid>
                  </Box>
                )}
              </Paper>
            )}

            <OverviewTab summary={summary} />
          </>
        )}
        
        {activeTab === 1 && (
          <TransactionsTab
            transactions={transactions}
            categories={categories}
            transactionType={transactionType}
            setTransactionType={setTransactionType}
            searchQuery={searchQuery}
            setSearchQuery={setSearchQuery}
            selectedCategory={selectedCategory}
            setSelectedCategory={setSelectedCategory}
            onDelete={handleDeleteTransaction}
            onRefresh={() => { fetchTransactions(); fetchSummary(); }}   // totals too (ACC-1)
            dupRefreshKey={dupRefresh}
            currentPage={currentPage}
            totalPages={totalPages}
            totalTransactions={totalTransactions}
            perPage={perPage}
            setCurrentPage={setCurrentPage}
            setPerPage={setPerPage}
          />
        )}
        
        {activeTab === 2 && (
          <CategoriesTab
            categories={categories}
            onRefresh={fetchCategories}
          />
        )}
      </Container>

      {/* Upload Dialog */}
      <UploadDialog
        open={uploadDialogOpen}
        onClose={() => setUploadDialogOpen(false)}
        onComplete={handleImportComplete}
      />

      {/* Add Transaction Dialog */}
      <AddTransactionDialog
        open={addTransactionOpen}
        onClose={() => setAddTransactionOpen(false)}
        categories={categories}
        onSuccess={() => {
          setAddTransactionOpen(false);
          fetchTransactions();
          fetchSummary();
        }}
      />

      {/* Export Accountant Pack Dialog */}
      <Dialog
        open={showExportModal}
        onClose={() => setShowExportModal(false)}
        maxWidth="sm"
        fullWidth
      >
        <DialogTitle>Export Accountant Pack</DialogTitle>
        <DialogContent>
          <Typography variant="body2" color="text.secondary" sx={{ mb: 3 }}>
            An Excel workbook for your accountant: P&L and balance sheet with last year alongside, aged debtors and creditors at the year end, invoices, transactions, loose ends to tidy, and points to discuss. Leave the dates blank for your last completed financial year.
          </Typography>
          <Box sx={{ display: 'flex', flexDirection: 'column', gap: 2.5 }}>
            <TextField
              label="Period Start"
              type="date"
              value={exportPeriodStart}
              onChange={(e) => setExportPeriodStart(e.target.value)}
              InputLabelProps={{ shrink: true }}
              helperText="Blank: the start of your last completed financial year"
              fullWidth
            />
            <TextField
              label="Period End"
              type="date"
              value={exportPeriodEnd}
              onChange={(e) => setExportPeriodEnd(e.target.value)}
              InputLabelProps={{ shrink: true }}
              helperText="Blank: your last financial year end (from Xero; otherwise 5 April)"
              fullWidth
            />
          </Box>
          {xeroStatus?.connected ? (
            <Paper
              elevation={0}
              sx={{
                mt: 2, p: 1.5, display: 'flex', alignItems: 'center', gap: 1.5,
                bgcolor: 'success.50', border: '1px solid', borderColor: 'success.200', borderRadius: 1,
              }}
            >
              <CheckCircleOutlineIcon sx={{ color: 'success.main', fontSize: 20 }} />
              <Typography variant="body2" color="success.dark">
                Xero connected: includes P&L, Balance Sheet, Trial Balance, Aged Debtors and Creditors
              </Typography>
            </Paper>
          ) : (
            <Paper
              elevation={0}
              sx={{
                mt: 2, p: 1.5, display: 'flex', alignItems: 'center', gap: 1.5,
                bgcolor: 'warning.50', border: '1px solid', borderColor: 'warning.200', borderRadius: 1,
              }}
            >
              <LinkIcon sx={{ color: 'warning.main', fontSize: 20 }} />
              <Typography variant="body2" color="warning.dark">
                Without Xero the pack has a cash-basis P&L from your transactions; connect Xero for the balance sheet and aged reports
              </Typography>
            </Paper>
          )}
        </DialogContent>
        <DialogActions sx={{ px: 3, pb: 2 }}>
          <Button onClick={() => setShowExportModal(false)}>Cancel</Button>
          <Button
            variant="contained"
            onClick={handleExportAccountantPack}
            disabled={exportLoading}
            startIcon={exportLoading ? <CircularProgress size={16} /> : <FileDownloadIcon />}
          >
            {exportLoading ? 'Generating...' : 'Download Accountant Pack'}
          </Button>
        </DialogActions>
      </Dialog>

      {/* Snackbar for notifications */}
      <Snackbar
        open={snackbar.open}
        autoHideDuration={6000}
        onClose={() => setSnackbar(prev => ({ ...prev, open: false }))}
        anchorOrigin={{ vertical: 'bottom', horizontal: 'center' }}
      >
        <Alert
          onClose={() => setSnackbar(prev => ({ ...prev, open: false }))}
          severity={snackbar.severity}
          sx={{ width: '100%' }}
        >
          {snackbar.message}
        </Alert>
      </Snackbar>
    </Box>
  );
};

// ============== Overview Tab ==============

const OverviewTab: React.FC<{ summary: Summary | null }> = ({ summary }) => {
  if (!summary) return null;

  const COLORS = ['#10B981', '#3B82F6', '#8B5CF6', '#F59E0B', '#EF4444', '#EC4899', '#6366F1', '#14B8A6'];

  return (
    <Grid container spacing={3}>
      {/* Row 1: Bar Chart + Line Chart (side by side) */}
      
      {/* Income vs Expenses Trend Bar Chart */}
      <Grid size={{ xs: 12, md: 6 }}>
        <Paper sx={{ p: 3 }}>
          <Typography variant="h6" gutterBottom>
            Income vs Expenses Trend
          </Typography>
          {summary.trend.length > 0 ? (
            <Box sx={{ height: 400 }}>
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={summary.trend} margin={{ top: 10, right: 30, left: 10, bottom: 10 }}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#e0e0e0" />
                  <XAxis 
                    dataKey="month" 
                    tick={{ fontSize: 12 }}
                    axisLine={{ stroke: '#e0e0e0' }}
                    tickFormatter={(value) => {
                      const [year, month] = value.split('-');
                      return new Date(parseInt(year), parseInt(month) - 1).toLocaleDateString('en-GB', { month: 'short' });
                    }}
                  />
                  <YAxis 
                    tick={{ fontSize: 12 }}
                    axisLine={{ stroke: '#e0e0e0' }}
                    tickFormatter={(value) => `£${value.toLocaleString()}`}
                  />
                  <RechartsTooltip 
                    formatter={(value: number) => `£${value.toLocaleString()}`}
                    contentStyle={{ borderRadius: 8 }}
                  />
                  <Legend />
                  <Bar dataKey="income" name="Income" fill="#10B981" radius={[4, 4, 0, 0]} />
                  <Bar dataKey="expense" name="Expenses" fill="#EF4444" radius={[4, 4, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            </Box>
          ) : (
            <Box sx={{ height: 400, display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
              <Typography color="text.secondary">No trend data available</Typography>
            </Box>
          )}
        </Paper>
      </Grid>

      {/* Net Profit/Loss Trend Line Chart */}
      <Grid size={{ xs: 12, md: 6 }}>
        <Paper sx={{ p: 3 }}>
          <Typography variant="h6" gutterBottom>
            Net Profit/Loss Trend
          </Typography>
          {summary.trend.length > 0 ? (
            <Box sx={{ height: 400 }}>
              <ResponsiveContainer width="100%" height="100%">
                <LineChart
                  data={summary.trend.map(item => ({
                    ...item,
                    net: item.income - item.expense
                  }))}
                  margin={{ top: 10, right: 30, left: 10, bottom: 10 }}
                >
                  <CartesianGrid strokeDasharray="3 3" stroke="#e0e0e0" />
                  <XAxis 
                    dataKey="month" 
                    tick={{ fontSize: 12 }}
                    axisLine={{ stroke: '#e0e0e0' }}
                    tickFormatter={(value) => {
                      const [year, month] = value.split('-');
                      return new Date(parseInt(year), parseInt(month) - 1).toLocaleDateString('en-GB', { month: 'short' });
                    }}
                  />
                  <YAxis 
                    tick={{ fontSize: 12 }}
                    axisLine={{ stroke: '#e0e0e0' }}
                    tickFormatter={(value) => `£${value.toLocaleString()}`}
                  />
                  <RechartsTooltip 
                    formatter={(value: number) => [`£${value.toLocaleString()}`, 'Net']}
                    contentStyle={{ borderRadius: 8 }}
                  />
                  <ReferenceLine y={0} stroke="#666" strokeDasharray="3 3" />
                  <Line 
                    type="monotone" 
                    dataKey="net" 
                    stroke="#6366f1" 
                    strokeWidth={3}
                    dot={{ fill: '#6366f1', strokeWidth: 2, r: 5 }}
                    activeDot={{ r: 8, fill: '#8b5cf6' }}
                  />
                </LineChart>
              </ResponsiveContainer>
            </Box>
          ) : (
            <Box sx={{ height: 400, display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
              <Typography color="text.secondary">No trend data available</Typography>
            </Box>
          )}
        </Paper>
      </Grid>

      {/* Row 2: Pie Charts with side legends */}
      
      {/* Income by Category */}
      <Grid size={{ xs: 12, md: 6 }}>
        <Paper sx={{ p: 3 }}>
          <Typography variant="h6" gutterBottom>
            Income by Category
          </Typography>
          {summary.categories.income.length > 0 ? (
            <Box sx={{ height: 400, display: 'flex', alignItems: 'center' }}>
              <ResponsiveContainer width="60%" height="100%">
                <PieChart>
                  <Pie
                    data={summary.categories.income}
                    dataKey="total"
                    nameKey="name"
                    cx="50%"
                    cy="50%"
                    innerRadius={50}
                    outerRadius={90}
                    paddingAngle={2}
                    label={false}
                  >
                    {summary.categories.income.map((entry, index) => (
                      <Cell key={entry.name} fill={entry.color || COLORS[index % COLORS.length]} />
                    ))}
                  </Pie>
                  <RechartsTooltip 
                    formatter={(value: number) => `£${value.toLocaleString()}`}
                    contentStyle={{ borderRadius: 8 }}
                  />
                </PieChart>
              </ResponsiveContainer>
              <Box sx={{ width: '40%', maxHeight: 380, overflowY: 'auto', pl: 2 }}>
                {summary.categories.income.slice(0, 10).map((entry, index) => (
                  <Box key={entry.name} sx={{ display: 'flex', alignItems: 'center', gap: 1, mb: 1 }}>
                    <Box sx={{ 
                      width: 12, 
                      height: 12, 
                      borderRadius: '50%', 
                      bgcolor: entry.color || COLORS[index % COLORS.length],
                      flexShrink: 0
                    }} />
                    <Typography variant="body2" noWrap sx={{ flex: 1 }}>
                      {entry.name}
                    </Typography>
                    <Typography variant="body2" fontWeight={600} color="success.main" sx={{ flexShrink: 0 }}>
                      £{entry.total.toLocaleString()}
                    </Typography>
                  </Box>
                ))}
              </Box>
            </Box>
          ) : (
            <Box sx={{ height: 400, display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
              <Typography color="text.secondary">No income data</Typography>
            </Box>
          )}
        </Paper>
      </Grid>

      {/* Expenses by Category */}
      <Grid size={{ xs: 12, md: 6 }}>
        <Paper sx={{ p: 3 }}>
          <Typography variant="h6" gutterBottom>
            Expenses by Category
          </Typography>
          {summary.categories.expense.length > 0 ? (
            <Box sx={{ height: 400, display: 'flex', alignItems: 'center' }}>
              <ResponsiveContainer width="60%" height="100%">
                <PieChart>
                  <Pie
                    data={summary.categories.expense}
                    dataKey="total"
                    nameKey="name"
                    cx="50%"
                    cy="50%"
                    innerRadius={50}
                    outerRadius={90}
                    paddingAngle={2}
                    label={false}
                  >
                    {summary.categories.expense.map((entry, index) => (
                      <Cell key={entry.name} fill={entry.color || COLORS[index % COLORS.length]} />
                    ))}
                  </Pie>
                  <RechartsTooltip 
                    formatter={(value: number) => `£${value.toLocaleString()}`}
                    contentStyle={{ borderRadius: 8 }}
                  />
                </PieChart>
              </ResponsiveContainer>
              <Box sx={{ width: '40%', maxHeight: 380, overflowY: 'auto', pl: 2 }}>
                {summary.categories.expense.slice(0, 10).map((entry, index) => (
                  <Box key={entry.name} sx={{ display: 'flex', alignItems: 'center', gap: 1, mb: 1 }}>
                    <Box sx={{ 
                      width: 12, 
                      height: 12, 
                      borderRadius: '50%', 
                      bgcolor: entry.color || COLORS[index % COLORS.length],
                      flexShrink: 0
                    }} />
                    <Typography variant="body2" noWrap sx={{ flex: 1 }}>
                      {entry.name}
                    </Typography>
                    <Typography variant="body2" fontWeight={600} color="error.main" sx={{ flexShrink: 0 }}>
                      £{entry.total.toLocaleString()}
                    </Typography>
                  </Box>
                ))}
              </Box>
            </Box>
          ) : (
            <Box sx={{ height: 400, display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
              <Typography color="text.secondary">No expense data</Typography>
            </Box>
          )}
        </Paper>
      </Grid>
    </Grid>
  );
};

// ============== Transactions Tab ==============

interface TransactionsTabProps {
  transactions: Transaction[];
  categories: Category[];
  transactionType: 'all' | 'income' | 'expense';
  setTransactionType: (type: 'all' | 'income' | 'expense') => void;
  searchQuery: string;
  setSearchQuery: (query: string) => void;
  selectedCategory: string;
  setSelectedCategory: (id: string) => void;
  onDelete: (id: string) => void;
  onRefresh: () => void;
  dupRefreshKey?: number;
  currentPage: number;
  totalPages: number;
  totalTransactions: number;
  perPage: number;
  setCurrentPage: (page: number | ((p: number) => number)) => void;
  setPerPage: (size: number) => void;
}

// ACC-1 (Mike, 1 Nov 2026): uploads hidden because Xero has the same
// transaction, and possible duplicates left for the owner to decide.
interface DupRow { id: string; date: string; description: string; amount: number; type: string; archived: boolean }
function DuplicatesPanel({ onChanged, refreshKey }: { onChanged: () => void; refreshKey?: number }) {
  const [data, setData] = useState<{ review: { xero: DupRow | null; uploads: DupRow[] }[]; hidden: { upload: DupRow | null; xero: DupRow | null }[] } | null>(null);
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const load = useCallback(() => {
    apiRequest('GET', '/v1/accounting/duplicates').then(r => r.json()).then(setData).catch(() => setData(null));
  }, []);
  useEffect(() => { load(); }, [load, refreshKey]);   // ACC-1: reloads after every sync
  if (!data || (data.review.length === 0 && data.hidden.length === 0)) return null;
  const gbp = (n: number) => `£${Math.abs(n).toLocaleString('en-GB', { minimumFractionDigits: 2 })}`;
  const line = (r: DupRow | null) => r ? `${new Date(r.date).toLocaleDateString('en-GB')} · ${r.description} · ${r.type === 'income' ? '+' : '-'}${gbp(r.amount)}` : '(no longer present)';
  async function decide(id: string, action: 'hide' | 'keep', xeroId?: string) {
    setBusy(true);
    try { await apiRequest('POST', '/v1/accounting/duplicates/resolve', { upload_id: id, action, xero_id: xeroId }); load(); onChanged(); }
    finally { setBusy(false); }
  }
  return (
    <Alert severity={data.review.length ? 'warning' : 'info'} sx={{ mb: 2 }}
      action={<Button size="small" onClick={() => setOpen(o => !o)}>{open ? 'Close' : 'Review'}</Button>}>
      {data.review.length > 0 && `${data.review.length} possible duplicate${data.review.length === 1 ? '' : 's'} between Xero and your uploads need a decision. `}
      {data.hidden.length > 0 && `${data.hidden.length} uploaded transaction${data.hidden.length === 1 ? '' : 's'} hidden because Xero has the same one.`}
      {open && <Box sx={{ mt: 1 }}>
        {data.review.map((r, i) => <Box key={i} sx={{ mb: 1.5 }}>
          <Typography variant="body2"><strong>Xero:</strong> {line(r.xero)}</Typography>
          {r.uploads.map(u => <Box key={u.id} sx={{ display: 'flex', gap: 1, alignItems: 'center', flexWrap: 'wrap' }}>
            <Typography variant="body2">Uploaded: {line(u)}</Typography>
            <Button size="small" disabled={busy} onClick={() => decide(u.id, 'hide', r.xero?.id)}>Hide (duplicate)</Button>
            <Button size="small" disabled={busy} onClick={() => decide(u.id, 'keep', r.xero?.id)}>Keep (different)</Button>
          </Box>)}
        </Box>)}
        {data.hidden.map(h => h.upload && <Box key={h.upload.id} sx={{ display: 'flex', gap: 1, alignItems: 'center', flexWrap: 'wrap' }}>
          <Typography variant="body2">Hidden upload: {line(h.upload)} — same as Xero: {line(h.xero)}</Typography>
          <Button size="small" disabled={busy} onClick={() => decide(h.upload!.id, 'keep', h.xero?.id)}>Restore</Button>
        </Box>)}
      </Box>}
    </Alert>
  );
}

const TransactionsTab: React.FC<TransactionsTabProps> = ({
  dupRefreshKey,
  transactions,
  categories,
  transactionType,
  setTransactionType,
  searchQuery,
  setSearchQuery,
  selectedCategory,
  setSelectedCategory,
  onDelete,
  onRefresh,
  currentPage,
  totalPages,
  totalTransactions,
  perPage,
  setCurrentPage,
  setPerPage,
}) => {
  const [selectedTransactions, setSelectedTransactions] = useState<string[]>([]);
  const [editModalOpen, setEditModalOpen] = useState(false);
  const [editingTransaction, setEditingTransaction] = useState<Transaction & { category_id?: string } | null>(null);
  const [saving, setSaving] = useState(false);

  const handleSaveTransaction = async () => {
    if (!editingTransaction) return;
    
    setSaving(true);
    try {
      const session = await supabase.auth.getSession();
      const response = await fetch(
        `${config.apiBaseUrl}/v1/accounting/transactions/${editingTransaction.id}`,
        {
          method: 'PATCH',
          headers: {
            'Content-Type': 'application/json',
            'Authorization': `Bearer ${session.data.session?.access_token}`
          },
          body: JSON.stringify({
            category_id: editingTransaction.category_id || null,
            description: editingTransaction.description || '',
            payee_payer: editingTransaction.payee_payer || ''
          })
        }
      );
      
      if (response.ok) {
        setEditModalOpen(false);
        setEditingTransaction(null);
        onRefresh();
      } else {
        const error = await response.json();
        alert(`Failed to update: ${error.detail || 'Unknown error'}`);
      }
    } catch (error) {
      console.error('Update transaction error:', error);
      alert('Failed to update transaction. Please try again.');
    } finally {
      setSaving(false);
    }
  };

  const handleBulkDelete = async () => {
    if (!window.confirm(`Are you sure you want to delete ${selectedTransactions.length} transaction${selectedTransactions.length > 1 ? 's' : ''}? This cannot be undone.`)) {
      return;
    }
    
    try {
      const session = await supabase.auth.getSession();
      const response = await fetch(`${config.apiBaseUrl}/v1/accounting/transactions/bulk-delete`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'Authorization': `Bearer ${session.data.session?.access_token}`
        },
        body: JSON.stringify({ transaction_ids: selectedTransactions })
      });
      
      if (response.ok) {
        const data = await response.json();
        alert(`Successfully deleted ${data.deleted_count} transactions`);
        setSelectedTransactions([]);
        onRefresh();
      } else {
        const error = await response.json();
        alert(`Failed to delete: ${error.detail || 'Unknown error'}`);
      }
    } catch (error) {
      console.error('Bulk delete error:', error);
      alert('Failed to delete transactions. Please try again.');
    }
  };

  return (
    <Box>
      <DuplicatesPanel onChanged={onRefresh} refreshKey={dupRefreshKey} />
      {/* Filters */}
      <Card sx={{ mb: 3, p: 2 }}>
        <Box sx={{ display: 'flex', gap: 2, flexWrap: 'wrap', alignItems: 'center' }}>
          <TextField
            placeholder="Search transactions..."
            size="small"
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            sx={{ minWidth: 250 }}
            InputProps={{
              startAdornment: (
                <InputAdornment position="start">
                  <SearchIcon color="action" />
                </InputAdornment>
              ),
              endAdornment: searchQuery && (
                <InputAdornment position="end">
                  <IconButton size="small" onClick={() => setSearchQuery('')}>
                    <ClearIcon fontSize="small" />
                  </IconButton>
                </InputAdornment>
              ),
            }}
          />

          <Box sx={{ display: 'flex', gap: 1 }}>
            {(['all', 'income', 'expense'] as const).map((type) => (
              <Chip
                key={type}
                label={type.charAt(0).toUpperCase() + type.slice(1)}
                onClick={() => setTransactionType(type)}
                color={transactionType === type ? (type === 'income' ? 'success' : type === 'expense' ? 'error' : 'primary') : 'default'}
                variant={transactionType === type ? 'filled' : 'outlined'}
              />
            ))}
          </Box>

          <FormControl size="small" sx={{ minWidth: 150 }}>
            <InputLabel>Category</InputLabel>
            <Select
              value={selectedCategory}
              label="Category"
              onChange={(e) => setSelectedCategory(e.target.value)}
            >
              <MenuItem value="">All Categories</MenuItem>
              {categories.map((cat) => (
                <MenuItem key={cat.id} value={cat.id}>
                  <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
                    <Box sx={{ width: 8, height: 8, borderRadius: '50%', bgcolor: cat.color }} />
                    {cat.name}
                  </Box>
                </MenuItem>
              ))}
            </Select>
          </FormControl>

          <Box sx={{ ml: 'auto' }}>
            <IconButton onClick={onRefresh}>
              <RefreshIcon />
            </IconButton>
          </Box>
        </Box>
      </Card>

      {/* Bulk Actions Toolbar */}
      {selectedTransactions.length > 0 && (
        <Box sx={{ 
          display: 'flex', 
          alignItems: 'center', 
          gap: 2, 
          p: 2, 
          bgcolor: 'action.selected',
          borderRadius: 1,
          mb: 2
        }}>
          <Typography variant="body2" fontWeight={600}>
            {selectedTransactions.length} transaction{selectedTransactions.length > 1 ? 's' : ''} selected
          </Typography>
          
          <Button
            size="small"
            color="error"
            variant="outlined"
            startIcon={<DeleteIcon />}
            onClick={handleBulkDelete}
          >
            Delete Selected
          </Button>
          
          <Button
            size="small"
            variant="text"
            onClick={() => setSelectedTransactions([])}
          >
            Clear Selection
          </Button>
        </Box>
      )}

      {/* Transactions Table */}
      <TableContainer component={Paper}>
        <Table>
          <TableHead>
            <TableRow>
              <TableCell padding="checkbox">
                <Checkbox
                  indeterminate={selectedTransactions.length > 0 && selectedTransactions.length < transactions.length}
                  checked={transactions.length > 0 && selectedTransactions.length === transactions.length}
                  onChange={(e) => {
                    if (e.target.checked) {
                      setSelectedTransactions(transactions.map(t => t.id));
                    } else {
                      setSelectedTransactions([]);
                    }
                  }}
                />
              </TableCell>
              <TableCell>Date</TableCell>
              <TableCell>Description</TableCell>
              <TableCell>Category</TableCell>
              <TableCell>Payee/Payer</TableCell>
              <TableCell align="right">Amount</TableCell>
              <TableCell align="center">Actions</TableCell>
            </TableRow>
          </TableHead>
          <TableBody>
            {transactions.length === 0 ? (
              <TableRow>
                <TableCell colSpan={7} align="center" sx={{ py: 4 }}>
                  <Typography color="text.secondary">
                    {searchQuery || selectedCategory ? 'No transactions match your filters' : 'No transactions yet'}
                  </Typography>
                </TableCell>
              </TableRow>
            ) : (
              transactions.map((transaction) => (
                <TableRow
                  key={transaction.id}
                  hover
                  selected={selectedTransactions.includes(transaction.id)}
                  sx={{ cursor: 'pointer' }}
                  onClick={() => {
                    setEditingTransaction({
                      ...transaction,
                      category_id: transaction.category?.id || ''
                    });
                    setEditModalOpen(true);
                  }}
                >
                  <TableCell padding="checkbox" onClick={(e) => e.stopPropagation()}>
                    <Checkbox
                      checked={selectedTransactions.includes(transaction.id)}
                      onChange={(e) => {
                        if (e.target.checked) {
                          setSelectedTransactions(prev => [...prev, transaction.id]);
                        } else {
                          setSelectedTransactions(prev => prev.filter(id => id !== transaction.id));
                        }
                      }}
                    />
                  </TableCell>
                  <TableCell>
                    {new Date(transaction.transaction_date).toLocaleDateString('en-GB', {
                      day: 'numeric',
                      month: 'short',
                      year: 'numeric'
                    })}
                  </TableCell>
                  <TableCell>
                    <Typography variant="body2" fontWeight={500}>
                      {transaction.description}
                    </Typography>
                    {transaction.reference && (
                      <Typography variant="caption" color="text.secondary">
                        Ref: {transaction.reference}
                      </Typography>
                    )}
                  </TableCell>
                  <TableCell>
                    {transaction.category ? (
                      <Chip
                        size="small"
                        label={transaction.category.name}
                        sx={{
                          bgcolor: `${transaction.category.color}20`,
                          color: transaction.category.color,
                          fontWeight: 500
                        }}
                      />
                    ) : (
                      <Typography variant="caption" color="text.secondary">
                        Uncategorized
                      </Typography>
                    )}
                  </TableCell>
                  <TableCell>
                    {transaction.payee_payer || '—'}
                    {transaction.source && <Typography variant="caption" color="text.secondary" component="div">
                      {SOURCE_LABEL[transaction.source] || transaction.source}</Typography>}
                  </TableCell>
                  <TableCell align="right">
                    <Typography
                      fontWeight={600}
                      color={transaction.type === 'income' ? 'success.main' : 'error.main'}
                    >
                      {transaction.type === 'income' ? '+' : '-'}
                      £{Math.abs(transaction.amount).toLocaleString('en-GB', { minimumFractionDigits: 2 })}
                    </Typography>
                  </TableCell>
                  <TableCell align="center" onClick={(e) => e.stopPropagation()}>
                    <IconButton size="small" onClick={() => onDelete(transaction.id)}>
                      <DeleteIcon fontSize="small" />
                    </IconButton>
                  </TableCell>
                </TableRow>
              ))
            )}
          </TableBody>
        </Table>
      </TableContainer>

      {/* ─── Pagination Controls ──────────────────────────── */}
      {totalPages > 0 && (
        <Box
          sx={{
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            mt: 2,
            pt: 2,
            borderTop: 1,
            borderColor: 'divider',
            flexWrap: 'wrap',
            gap: 1,
          }}
        >
          <Typography variant="body2" color="text.secondary">
            Showing {Math.min((currentPage - 1) * perPage + 1, totalTransactions)}–{Math.min(currentPage * perPage, totalTransactions)} of {totalTransactions.toLocaleString()} transactions
          </Typography>

          <Box sx={{ display: 'flex', alignItems: 'center', gap: 0.5 }}>
            <Button size="small" disabled={currentPage === 1} onClick={() => setCurrentPage(1)} sx={{ minWidth: 36 }}>
              ««
            </Button>
            <Button size="small" disabled={currentPage === 1} onClick={() => setCurrentPage((p: number) => Math.max(1, p - 1))} sx={{ minWidth: 36 }}>
              «
            </Button>
            {(() => {
              const pages: number[] = [];
              let start = Math.max(1, currentPage - 2);
              const end = Math.min(totalPages, start + 4);
              if (end - start < 4) start = Math.max(1, end - 4);
              for (let i = start; i <= end; i++) pages.push(i);
              return pages.map((p) => (
                <Button
                  key={p}
                  size="small"
                  variant={p === currentPage ? 'contained' : 'text'}
                  onClick={() => setCurrentPage(p)}
                  sx={{ minWidth: 36 }}
                >
                  {p}
                </Button>
              ));
            })()}
            <Button size="small" disabled={currentPage === totalPages} onClick={() => setCurrentPage((p: number) => Math.min(totalPages, p + 1))} sx={{ minWidth: 36 }}>
              »
            </Button>
            <Button size="small" disabled={currentPage === totalPages} onClick={() => setCurrentPage(totalPages)} sx={{ minWidth: 36 }}>
              »»
            </Button>
          </Box>

          <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
            <Typography variant="body2" color="text.secondary">Per page:</Typography>
            <Select
              size="small"
              value={perPage}
              onChange={(e) => {
                setPerPage(Number(e.target.value));
                setCurrentPage(1);
              }}
              sx={{ minWidth: 70, height: 32 }}
            >
              <MenuItem value={25}>25</MenuItem>
              <MenuItem value={50}>50</MenuItem>
              <MenuItem value={100}>100</MenuItem>
              <MenuItem value={200}>200</MenuItem>
            </Select>
          </Box>
        </Box>
      )}

      {/* Edit Transaction Modal */}
      <Dialog 
        open={editModalOpen} 
        onClose={() => {
          setEditModalOpen(false);
          setEditingTransaction(null);
        }} 
        maxWidth="sm" 
        fullWidth
      >
        <DialogTitle>Edit Transaction</DialogTitle>
        <DialogContent>
          {editingTransaction && (
            <Box sx={{ pt: 2, display: 'flex', flexDirection: 'column', gap: 3 }}>
              {/* Show transaction date and amount as read-only info */}
              <Box sx={{ display: 'flex', gap: 2, color: 'text.secondary' }}>
                <Typography variant="body2">
                  Date: {new Date(editingTransaction.transaction_date).toLocaleDateString()}
                </Typography>
                <Typography variant="body2">
                  Amount: £{Math.abs(editingTransaction.amount).toFixed(2)}
                </Typography>
                <Typography variant="body2">
                  Type: {editingTransaction.type}
                </Typography>
              </Box>
              
              <TextField
                label="Description"
                fullWidth
                multiline
                rows={2}
                value={editingTransaction.description || ''}
                onChange={(e) => setEditingTransaction({
                  ...editingTransaction,
                  description: e.target.value
                })}
              />
              
              <FormControl fullWidth>
                <InputLabel>Category</InputLabel>
                <Select
                  value={editingTransaction.category_id || ''}
                  label="Category"
                  onChange={(e) => setEditingTransaction({
                    ...editingTransaction,
                    category_id: e.target.value
                  })}
                >
                  <MenuItem value="">
                    <em>Uncategorized</em>
                  </MenuItem>
                  {categories.map((cat) => (
                    <MenuItem key={cat.id} value={cat.id}>{cat.name}</MenuItem>
                  ))}
                </Select>
              </FormControl>
              
              <TextField
                label="Payee / Payer"
                fullWidth
                value={editingTransaction.payee_payer || ''}
                onChange={(e) => setEditingTransaction({
                  ...editingTransaction,
                  payee_payer: e.target.value
                })}
                helperText="Who paid you or who you paid"
              />
            </Box>
          )}
        </DialogContent>
        <DialogActions>
          <Button 
            onClick={() => {
              setEditModalOpen(false);
              setEditingTransaction(null);
            }}
          >
            Cancel
          </Button>
          <Button 
            variant="contained" 
            onClick={handleSaveTransaction}
            disabled={saving}
          >
            {saving ? 'Saving...' : 'Save Changes'}
          </Button>
        </DialogActions>
      </Dialog>
    </Box>
  );
};

// ============== Categories Tab ==============

const CategoriesTab: React.FC<{ categories: Category[]; onRefresh: () => void }> = ({
  categories,
  onRefresh,
}) => {
  const [addDialogOpen, setAddDialogOpen] = useState(false);
  const [newCategory, setNewCategory] = useState<{ name: string; type: 'income' | 'expense'; color: string }>({ name: '', type: 'expense', color: '#6B7280' });
  const [saving, setSaving] = useState(false);

  const incomeCategories = categories.filter((c) => c.type === 'income');
  const expenseCategories = categories.filter((c) => c.type === 'expense');

  const handleAddCategory = async () => {
    if (!newCategory.name.trim()) return;
    
    setSaving(true);
    try {
      const response = await apiRequest('POST', '/v1/accounting/categories', newCategory);
      if (response.ok) {
        setAddDialogOpen(false);
        setNewCategory({ name: '', type: 'expense', color: '#6B7280' });
        onRefresh();
      }
    } catch (error) {
      console.error('Failed to create category:', error);
    } finally {
      setSaving(false);
    }
  };

  return (
    <Box>
      <Box sx={{ mb: 3, display: 'flex', justifyContent: 'flex-end' }}>
        <Button
          variant="contained"
          startIcon={<AddIcon />}
          onClick={() => setAddDialogOpen(true)}
        >
          Add Category
        </Button>
      </Box>

      <Grid container spacing={3}>
        <Grid size={{ xs: 12, md: 6 }}>
          <Card>
            <CardContent>
              <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, mb: 2 }}>
                <TrendingUpIcon color="success" />
                <Typography variant="h6">Income Categories</Typography>
              </Box>
              {incomeCategories.map((cat) => (
                <Box
                  key={cat.id}
                  sx={{
                    display: 'flex',
                    alignItems: 'center',
                    py: 1.5,
                    borderBottom: 1,
                    borderColor: 'divider',
                    '&:last-child': { borderBottom: 0 }
                  }}
                >
                  <Box sx={{ width: 16, height: 16, borderRadius: '4px', bgcolor: cat.color, mr: 2 }} />
                  <Typography sx={{ flex: 1 }}>{cat.name}</Typography>
                  {cat.is_default && (
                    <Chip label="Default" size="small" variant="outlined" />
                  )}
                </Box>
              ))}
              {incomeCategories.length === 0 && (
                <Typography color="text.secondary">No income categories</Typography>
              )}
            </CardContent>
          </Card>
        </Grid>

        <Grid size={{ xs: 12, md: 6 }}>
          <Card>
            <CardContent>
              <Box sx={{ display: 'flex', alignItems: 'center', gap: 1, mb: 2 }}>
                <TrendingDownIcon color="error" />
                <Typography variant="h6">Expense Categories</Typography>
              </Box>
              {expenseCategories.map((cat) => (
                <Box
                  key={cat.id}
                  sx={{
                    display: 'flex',
                    alignItems: 'center',
                    py: 1.5,
                    borderBottom: 1,
                    borderColor: 'divider',
                    '&:last-child': { borderBottom: 0 }
                  }}
                >
                  <Box sx={{ width: 16, height: 16, borderRadius: '4px', bgcolor: cat.color, mr: 2 }} />
                  <Typography sx={{ flex: 1 }}>{cat.name}</Typography>
                  {cat.is_default && (
                    <Chip label="Default" size="small" variant="outlined" />
                  )}
                </Box>
              ))}
              {expenseCategories.length === 0 && (
                <Typography color="text.secondary">No expense categories</Typography>
              )}
            </CardContent>
          </Card>
        </Grid>
      </Grid>

      {/* Add Category Dialog */}
      <Dialog open={addDialogOpen} onClose={() => setAddDialogOpen(false)} maxWidth="xs" fullWidth>
        <DialogTitle>Add Category</DialogTitle>
        <DialogContent>
          <Box sx={{ pt: 1, display: 'flex', flexDirection: 'column', gap: 2 }}>
            <TextField
              label="Category Name"
              fullWidth
              value={newCategory.name}
              onChange={(e) => setNewCategory({ ...newCategory, name: e.target.value })}
            />
            <FormControl fullWidth>
              <InputLabel>Type</InputLabel>
              <Select
                value={newCategory.type}
                label="Type"
                onChange={(e) => setNewCategory({ ...newCategory, type: e.target.value as 'income' | 'expense' })}
              >
                <MenuItem value="income">Income</MenuItem>
                <MenuItem value="expense">Expense</MenuItem>
              </Select>
            </FormControl>
            <TextField
              label="Color"
              type="color"
              fullWidth
              value={newCategory.color}
              onChange={(e) => setNewCategory({ ...newCategory, color: e.target.value })}
              InputProps={{
                inputProps: { style: { height: 40 } }
              }}
            />
          </Box>
        </DialogContent>
        <DialogActions>
          <Button onClick={() => setAddDialogOpen(false)}>Cancel</Button>
          <Button onClick={handleAddCategory} variant="contained" disabled={saving || !newCategory.name.trim()}>
            {saving ? <CircularProgress size={20} /> : 'Add Category'}
          </Button>
        </DialogActions>
      </Dialog>
    </Box>
  );
};

// ============== Upload Dialog ==============

const UploadDialog: React.FC<{
  open: boolean;
  onClose: () => void;
  onComplete: () => void;
}> = ({ open, onClose, onComplete }) => {
  const [activeStep, setActiveStep] = useState(0);
  const [file, setFile] = useState<File | null>(null);
  const [analyzing, setAnalyzing] = useState(false);
  const [importing, setImporting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  
  // Analysis results
  const [headers, setHeaders] = useState<string[]>([]);
  const [sampleRows, setSampleRows] = useState<string[][]>([]);
  const [rowCount, setRowCount] = useState(0);
  const [mapping, setMapping] = useState<ColumnMapping>({});
  
  // Import results
  const [importResult, setImportResult] = useState<{ success_count: number; error_count: number; errors: string[] } | null>(null);

  const steps = ['Upload File', 'Map Columns', 'Import'];

  const handleFileSelect = async (event: React.ChangeEvent<HTMLInputElement>) => {
    const selectedFile = event.target.files?.[0];
    if (!selectedFile) return;

    setFile(selectedFile);
    setError(null);
    setAnalyzing(true);

    try {
      const formData = new FormData();
      formData.append('file', selectedFile);

      const { data: { session } } = await supabase.auth.getSession();
      const token = session?.access_token;
      const response = await fetch(`${config.apiBaseUrl}/v1/accounting/upload/analyze`, {
        method: 'POST',
        headers: {
          'Authorization': `Bearer ${token}`,
        },
        body: formData,
      });
      
      if (response.ok) {
        const data = await response.json();
        setHeaders(data.headers);
        setSampleRows(data.sample_rows);
        setRowCount(data.row_count);
        setMapping(data.suggested_mapping || {});
        setActiveStep(1);
      } else {
        const errorData = await response.json();
        setError(errorData.detail || 'Failed to analyze file');
      }
    } catch (err) {
      setError('Failed to upload file');
    } finally {
      setAnalyzing(false);
    }
  };

  const handleImport = async () => {
    if (!file) return;

    setImporting(true);
    setError(null);

    try {
      const formData = new FormData();
      formData.append('file', file);
      formData.append('mapping', JSON.stringify(mapping));

      const { data: { session } } = await supabase.auth.getSession();
      const token = session?.access_token;
      const response = await fetch(`${config.apiBaseUrl}/v1/accounting/upload/import`, {
        method: 'POST',
        headers: {
          'Authorization': `Bearer ${token}`,
        },
        body: formData,
      });
      
      if (response.ok) {
        const data = await response.json();
        setImportResult(data);
        setActiveStep(2);
      } else {
        const errorData = await response.json();
        setError(errorData.detail || 'Failed to import file');
      }
    } catch (err) {
      setError('Failed to import file');
    } finally {
      setImporting(false);
    }
  };

  const handleClose = () => {
    setActiveStep(0);
    setFile(null);
    setHeaders([]);
    setSampleRows([]);
    setMapping({});
    setImportResult(null);
    setError(null);
    onClose();
  };

  const handleFinish = () => {
    handleClose();
    onComplete();
  };

  return (
    <Dialog open={open} onClose={handleClose} maxWidth="md" fullWidth>
      <DialogTitle>Import Spreadsheet</DialogTitle>
      <DialogContent>
        <Stepper activeStep={activeStep} sx={{ mb: 3 }}>
          {steps.map((label) => (
            <Step key={label}>
              <StepLabel>{label}</StepLabel>
            </Step>
          ))}
        </Stepper>

        {error && (
          <Alert severity="error" sx={{ mb: 2 }}>
            {error}
          </Alert>
        )}

        {/* Step 0: Upload */}
        {activeStep === 0 && (
          <Box sx={{ textAlign: 'center', py: 4 }}>
            <input
              type="file"
              accept=".csv,.xlsx,.xls"
              onChange={handleFileSelect}
              style={{ display: 'none' }}
              id="spreadsheet-upload"
            />
            <label htmlFor="spreadsheet-upload">
              <Button
                variant="outlined"
                component="span"
                size="large"
                startIcon={analyzing ? <CircularProgress size={20} /> : <UploadIcon />}
                disabled={analyzing}
              >
                {analyzing ? 'Analyzing...' : 'Select CSV or Excel File'}
              </Button>
            </label>
            <Typography variant="body2" color="text.secondary" sx={{ mt: 2 }}>
              Supported formats: CSV, XLSX, XLS
            </Typography>
          </Box>
        )}

        {/* Step 1: Map Columns */}
        {activeStep === 1 && (
          <Box>
            <Alert severity="info" sx={{ mb: 2 }}>
              We detected {rowCount} rows. Please verify the column mapping below.
            </Alert>

            <Grid container spacing={2} sx={{ mb: 3 }}>
              <Grid size={{ xs: 12, sm: 6 }}>
                <FormControl fullWidth size="small">
                  <InputLabel>Date Column *</InputLabel>
                  <Select
                    value={mapping.date_column || ''}
                    label="Date Column *"
                    onChange={(e) => setMapping({ ...mapping, date_column: e.target.value })}
                  >
                    <MenuItem value="">Select column</MenuItem>
                    {headers.map((h) => (
                      <MenuItem key={h} value={h}>{h}</MenuItem>
                    ))}
                  </Select>
                </FormControl>
              </Grid>
              <Grid size={{ xs: 12, sm: 6 }}>
                <FormControl fullWidth size="small">
                  <InputLabel>Description Column *</InputLabel>
                  <Select
                    value={mapping.description_column || ''}
                    label="Description Column *"
                    onChange={(e) => setMapping({ ...mapping, description_column: e.target.value })}
                  >
                    <MenuItem value="">Select column</MenuItem>
                    {headers.map((h) => (
                      <MenuItem key={h} value={h}>{h}</MenuItem>
                    ))}
                  </Select>
                </FormControl>
              </Grid>
              <Grid size={{ xs: 12, sm: 6 }}>
                <FormControl fullWidth size="small">
                  <InputLabel>Amount Column</InputLabel>
                  <Select
                    value={mapping.amount_column || ''}
                    label="Amount Column"
                    onChange={(e) => setMapping({ ...mapping, amount_column: e.target.value })}
                  >
                    <MenuItem value="">Select column</MenuItem>
                    {headers.map((h) => (
                      <MenuItem key={h} value={h}>{h}</MenuItem>
                    ))}
                  </Select>
                </FormControl>
              </Grid>
              <Grid size={{ xs: 12, sm: 6 }}>
                <FormControl fullWidth size="small">
                  <InputLabel>Income Column (Credit)</InputLabel>
                  <Select
                    value={mapping.income_column || ''}
                    label="Income Column (Credit)"
                    onChange={(e) => setMapping({ ...mapping, income_column: e.target.value })}
                  >
                    <MenuItem value="">Not used</MenuItem>
                    {headers.map((h) => (
                      <MenuItem key={h} value={h}>{h}</MenuItem>
                    ))}
                  </Select>
                </FormControl>
              </Grid>
              <Grid size={{ xs: 12, sm: 6 }}>
                <FormControl fullWidth size="small">
                  <InputLabel>Expense Column (Debit)</InputLabel>
                  <Select
                    value={mapping.expense_column || ''}
                    label="Expense Column (Debit)"
                    onChange={(e) => setMapping({ ...mapping, expense_column: e.target.value })}
                  >
                    <MenuItem value="">Not used</MenuItem>
                    {headers.map((h) => (
                      <MenuItem key={h} value={h}>{h}</MenuItem>
                    ))}
                  </Select>
                </FormControl>
              </Grid>
              <Grid size={{ xs: 12, sm: 6 }}>
                <FormControl fullWidth size="small">
                  <InputLabel>Reference Column</InputLabel>
                  <Select
                    value={mapping.reference_column || ''}
                    label="Reference Column"
                    onChange={(e) => setMapping({ ...mapping, reference_column: e.target.value })}
                  >
                    <MenuItem value="">Not used</MenuItem>
                    {headers.map((h) => (
                      <MenuItem key={h} value={h}>{h}</MenuItem>
                    ))}
                  </Select>
                </FormControl>
              </Grid>
            </Grid>

            {/* Preview Table */}
            <Typography variant="subtitle2" gutterBottom>
              Preview (first 5 rows)
            </Typography>
            <TableContainer component={Paper} variant="outlined" sx={{ maxHeight: 200 }}>
              <Table size="small" stickyHeader>
                <TableHead>
                  <TableRow>
                    {headers.map((h) => (
                      <TableCell key={h} sx={{ fontWeight: 600, bgcolor: softSurfaceStrong }}>
                        {h}
                      </TableCell>
                    ))}
                  </TableRow>
                </TableHead>
                <TableBody>
                  {sampleRows.map((row, i) => (
                    <TableRow key={i}>
                      {row.map((cell, j) => (
                        <TableCell key={j}>{cell}</TableCell>
                      ))}
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </TableContainer>
          </Box>
        )}

        {/* Step 2: Results */}
        {activeStep === 2 && importResult && (
          <Box sx={{ textAlign: 'center', py: 4 }}>
            <CheckCircleIcon sx={{ fontSize: 64, color: 'success.main', mb: 2 }} />
            <Typography variant="h6" gutterBottom>
              Import Complete
            </Typography>
            <Typography color="text.secondary" gutterBottom>
              Successfully imported {importResult.success_count} transactions
            </Typography>
            {importResult.error_count > 0 && (
              <Alert severity="warning" sx={{ mt: 2, textAlign: 'left' }}>
                {importResult.error_count} rows had errors and were skipped.
                {importResult.errors.length > 0 && (
                  <Box sx={{ mt: 1, fontSize: '0.875rem' }}>
                    {importResult.errors.slice(0, 5).map((err, i) => (
                      <div key={i}>{err}</div>
                    ))}
                  </Box>
                )}
              </Alert>
            )}
          </Box>
        )}
      </DialogContent>
      <DialogActions>
        <Button onClick={handleClose}>
          {activeStep === 2 ? 'Close' : 'Cancel'}
        </Button>
        {activeStep === 1 && (
          <Button
            variant="contained"
            onClick={handleImport}
            disabled={importing || !mapping.date_column || !mapping.description_column || (!mapping.amount_column && !mapping.income_column)}
          >
            {importing ? <CircularProgress size={20} /> : 'Import'}
          </Button>
        )}
        {activeStep === 2 && (
          <Button variant="contained" onClick={handleFinish}>
            Done
          </Button>
        )}
      </DialogActions>
    </Dialog>
  );
};

// ============== Add Transaction Dialog ==============

const AddTransactionDialog: React.FC<{
  open: boolean;
  onClose: () => void;
  categories: Category[];
  onSuccess: () => void;
}> = ({ open, onClose, categories, onSuccess }) => {
  const [saving, setSaving] = useState(false);
  const [form, setForm] = useState({
    transaction_date: new Date().toISOString().split('T')[0],
    description: '',
    amount: '',
    type: 'expense' as 'income' | 'expense',
    category_id: '',
    payee_payer: '',
    reference: '',
    notes: '',
  });

  const handleSubmit = async () => {
    if (!form.description || !form.amount) return;

    setSaving(true);
    try {
      const response = await apiRequest('POST', '/v1/accounting/transactions', {
        ...form,
        amount: parseFloat(form.amount),
        category_id: form.category_id || null,
      });

      if (response.ok) {
        setForm({
          transaction_date: new Date().toISOString().split('T')[0],
          description: '',
          amount: '',
          type: 'expense',
          category_id: '',
          payee_payer: '',
          reference: '',
          notes: '',
        });
        onSuccess();
      }
    } catch (error) {
      console.error('Failed to create transaction:', error);
    } finally {
      setSaving(false);
    }
  };

  const filteredCategories = categories.filter((c) => c.type === form.type);

  return (
    <Dialog open={open} onClose={onClose} maxWidth="sm" fullWidth>
      <DialogTitle>Add Transaction</DialogTitle>
      <DialogContent>
        <Box sx={{ pt: 1, display: 'flex', flexDirection: 'column', gap: 2 }}>
          <Box sx={{ display: 'flex', gap: 1 }}>
            <Chip
              label="Expense"
              onClick={() => setForm({ ...form, type: 'expense', category_id: '' })}
              color={form.type === 'expense' ? 'error' : 'default'}
              variant={form.type === 'expense' ? 'filled' : 'outlined'}
            />
            <Chip
              label="Income"
              onClick={() => setForm({ ...form, type: 'income', category_id: '' })}
              color={form.type === 'income' ? 'success' : 'default'}
              variant={form.type === 'income' ? 'filled' : 'outlined'}
            />
          </Box>

          <TextField
            label="Date"
            type="date"
            fullWidth
            value={form.transaction_date}
            onChange={(e) => setForm({ ...form, transaction_date: e.target.value })}
            InputLabelProps={{ shrink: true }}
          />

          <TextField
            label="Description"
            fullWidth
            value={form.description}
            onChange={(e) => setForm({ ...form, description: e.target.value })}
            required
          />

          <TextField
            label="Amount"
            type="number"
            fullWidth
            value={form.amount}
            onChange={(e) => setForm({ ...form, amount: e.target.value })}
            InputProps={{
              startAdornment: <InputAdornment position="start">£</InputAdornment>,
            }}
            required
          />

          <FormControl fullWidth>
            <InputLabel>Category</InputLabel>
            <Select
              value={form.category_id}
              label="Category"
              onChange={(e) => setForm({ ...form, category_id: e.target.value })}
            >
              <MenuItem value="">No category</MenuItem>
              {filteredCategories.map((cat) => (
                <MenuItem key={cat.id} value={cat.id}>
                  <Box sx={{ display: 'flex', alignItems: 'center', gap: 1 }}>
                    <Box sx={{ width: 8, height: 8, borderRadius: '50%', bgcolor: cat.color }} />
                    {cat.name}
                  </Box>
                </MenuItem>
              ))}
            </Select>
          </FormControl>

          <TextField
            label="Payee/Payer"
            fullWidth
            value={form.payee_payer}
            onChange={(e) => setForm({ ...form, payee_payer: e.target.value })}
          />

          <TextField
            label="Reference"
            fullWidth
            value={form.reference}
            onChange={(e) => setForm({ ...form, reference: e.target.value })}
            placeholder="Invoice number, receipt, etc."
          />

          <TextField
            label="Notes"
            fullWidth
            multiline
            rows={2}
            value={form.notes}
            onChange={(e) => setForm({ ...form, notes: e.target.value })}
          />
        </Box>
      </DialogContent>
      <DialogActions>
        <Button onClick={onClose}>Cancel</Button>
        <Button
          onClick={handleSubmit}
          variant="contained"
          disabled={saving || !form.description || !form.amount}
        >
          {saving ? <CircularProgress size={20} /> : 'Add Transaction'}
        </Button>
      </DialogActions>
    </Dialog>
  );
};

export default Accounting;
